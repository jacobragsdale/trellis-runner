"""The app's rows as the API returns them, and what a finished run is worth recording: its status, counts and headline
numbers, so a list of runs opens no snapshot."""

import json
import sqlite3
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, cast

from pydantic import Field, JsonValue, TypeAdapter

from trellis_studio import registry
from trellis_studio.api import problems, rollups
from trellis_studio.api.schemas import (
    Answer,
    DatasetInfo,
    KpiValue,
    RejectionReason,
    RuleSummary,
    RunDetail,
    RunPlan,
    RunStatus,
    RunSummary,
    SweepDetail,
    SweepPoint,
    SweepSummary,
    SweepVariant,
)
from trellis_studio.api.snapshots import Everyone, Snapshots, all_checks
from trellis_studio.registry import StudioModel

ORDERABLE: frozenset[RunStatus] = frozenset({"Completed", "Partial"})
SELECT_RUNS = "SELECT runs.*, (SELECT COUNT(*) FROM orders WHERE orders.run_id = runs.id AND orders.status = 'Active') AS active_order_count FROM runs"
_KPIS = TypeAdapter(list[KpiValue])
_VARIANTS = TypeAdapter(list[SweepVariant])


class RunResults(Answer):
    """The part of a run's record only its own page reads, kept as one JSON column."""

    compliance_summary: list[RuleSummary] = Field(default_factory=list)
    plan: RunPlan | None = None
    top_rejection_reasons: list[RejectionReason] = Field(default_factory=list)
    available_datasets: list[DatasetInfo] = Field(default_factory=list)


@dataclass(frozen=True)
class Measured:
    """A finished run as its record holds it."""

    status: RunStatus
    accepted: int
    rejected: int
    faults: int
    proposals: int
    gross_notional: float
    kpis: list[KpiValue]
    results: RunResults


def status_of(accepted: int, rejected: int, faults: int) -> RunStatus:
    """A run that accepted nobody is `Failed` only when the model's code raised; turned down by its rules, it is `Rejected`,
    and has tables to say why."""
    if accepted == 0:
        return "Failed" if faults else "Rejected"
    return "Partial" if rejected or faults else "Completed"


def measured(model: StudioModel, params: Mapping[str, JsonValue], snapshots: Snapshots, snapshot_id: str) -> Measured:
    """What a run just saved came to."""
    run, spec = snapshots.open(snapshot_id), model.spec
    tables = snapshots.tables(model, snapshot_id)
    trades = tables[spec.blotter.dataset]
    faulty = {portfolio for portfolio, reason in zip(run.reasons["portfolio_id"].astype(str), run.reasons["reason"].astype(str), strict=True) if rollups.is_fault(reason)}
    counts = Counter(
        "fault" if portfolio in faulty else status for portfolio, status in zip(run.portfolios["portfolio_id"].astype(str), run.portfolios["status"].astype(str), strict=True)
    )
    panel = rollups.compliance_panel(spec)
    return Measured(
        status=status_of(counts["accepted"], counts["rejected"], counts["fault"]),
        accepted=counts["accepted"],
        rejected=counts["rejected"],
        faults=counts["fault"],
        proposals=trades.num_rows,
        gross_notional=float(trades["face_usd"].to_numpy().sum()),
        kpis=rollups.kpi_values(spec, params, rollups.accepted_metrics(model, run), rollups.group_metrics(run)),
        results=RunResults(
            compliance_summary=[] if panel is None else rollups.rule_summaries(panel, all_checks(model, Everyone(run), panel.dataset)),
            plan=rollups.run_plan(run.info.plan),
            top_rejection_reasons=rollups.rejection_reasons(run.reasons),
            available_datasets=[DatasetInfo(name=dataset.name, title=dataset.title, row_count=tables[dataset.name].num_rows) for dataset in spec.datasets],
        ),
    )


# runs


def run_code(run_id: int) -> str:
    return f"TS-{run_id:04d}"


def run_row(db: sqlite3.Connection, run_id: int) -> sqlite3.Row:
    row = cast("sqlite3.Row | None", db.execute(f"{SELECT_RUNS} WHERE runs.id = ?", (run_id,)).fetchone())
    if row is None:
        raise problems.not_found(f"There is no run {run_id}.")
    return row


def solved(row: sqlite3.Row) -> str:
    """The snapshot of a run that has results, or why it has none."""
    if row["snapshot_id"] is None:
        waiting = row["status"] in {"Queued", "Running"}
        raise problems.conflict(f"{run_code(row['id'])} has no results{' yet: it is ' + row['status'].lower() if waiting else ': it did not finish'}.")
    return str(row["snapshot_id"])


def run_summary(row: sqlite3.Row) -> RunSummary:
    return RunSummary(**_summary_fields(row))


def run_detail(row: sqlite3.Row) -> RunDetail:
    results = RunResults() if row["results"] is None else RunResults.model_validate_json(row["results"])
    return RunDetail(
        **_summary_fields(row),
        snapshot_id=row["snapshot_id"],
        requested_portfolios=None if row["portfolios"] is None else json.loads(row["portfolios"]),
        compliance_summary=results.compliance_summary,
        plan=results.plan,
        top_rejection_reasons=results.top_rejection_reasons,
        available_datasets=results.available_datasets,
    )


def _summary_fields(row: sqlite3.Row) -> dict[str, Any]:
    started, finished, model = _moment(row["started_at"]), _moment(row["finished_at"]), registry.discover().get(row["model_id"])
    same = ("id", "model_id", "label", "preset_id", "status", "message", "portfolio_count", "accepted_count", "rejected_count", "fault_count", "proposal_count")
    also = ("active_order_count", "gross_notional_usd", "parent_run_id", "sweep_id", "variant_index")
    return {name: row[name] for name in (*same, *also)} | {
        "code": run_code(row["id"]),
        "params": json.loads(row["params"]),
        "as_of_date": date.fromisoformat(row["as_of_date"]),
        "kpis": rollups.restated(None if model is None else model.spec, json.loads(row["kpis"])),
        "has_results": row["snapshot_id"] is not None,
        "created_at": datetime.fromisoformat(row["created_at"]),
        "started_at": started,
        "finished_at": finished,
        "seconds": (finished - started).total_seconds() if started is not None and finished is not None else None,
    }


def _moment(text: str | None) -> datetime | None:
    return None if text is None else datetime.fromisoformat(text)


def dump_kpis(kpis: list[KpiValue]) -> str:
    return _KPIS.dump_json(kpis).decode()


# sweeps


class SolvedPoint(Answer):
    """A sweep's point as its record holds it: a `SweepPoint` less what the variant says and what came of it later."""

    x_value: float | None
    y_value: float | None
    table_values: dict[str, float | None]
    accepted_count: int
    rejected_count: int
    fault_count: int
    seconds: float
    is_frontier: bool


_POINTS = TypeAdapter(list[SolvedPoint])


def dump_variants(variants: list[SweepVariant]) -> str:
    return _VARIANTS.dump_json(variants).decode()


def dump_points(points: list[SolvedPoint]) -> str:
    return _POINTS.dump_json(points).decode()


def variants_of(row: sqlite3.Row) -> list[SweepVariant]:
    return _VARIANTS.validate_json(row["variants"])


def sweep_row(db: sqlite3.Connection, sweep_id: int) -> sqlite3.Row:
    row = cast("sqlite3.Row | None", db.execute("SELECT * FROM sweeps WHERE id = ?", (sweep_id,)).fetchone())
    if row is None:
        raise problems.not_found(f"There is no sweep {sweep_id}.")
    return row


def sweep_summary(model: StudioModel | None, row: sqlite3.Row) -> SweepSummary:
    return SweepSummary(**_sweep_fields(model, row))


def sweep_detail(model: StudioModel, row: sqlite3.Row, promoted: Mapping[int, int]) -> SweepDetail:
    """`promoted` is the latest run made of each point."""
    spec, variants = model.spec.sweep, variants_of(row)
    points = [
        SweepPoint(**variant.model_dump(), **point.model_dump(), promoted_run_id=promoted.get(variant.variant_index))
        for variant, point in zip(variants, _POINTS.validate_json(row["points"]), strict=False)  # none, until it completes
    ]
    return SweepDetail(
        **_sweep_fields(model, row),
        variants=variants,
        points=points,
        x_axis=spec.x,
        y_axis=spec.y,
        frontier=spec.frontier,
        reading=spec.reading,
        table_metrics=list(spec.table_metrics),
    )


def _sweep_fields(model: StudioModel | None, row: sqlite3.Row) -> dict[str, Any]:
    field = None if model is None or row["param_name"] is None else model.spec.param_fields().get(row["param_name"])
    same = ("id", "model_id", "base_run_id", "mode", "param_name", "status", "message")
    return {name: row[name] for name in same} | {
        "param_label": None if field is None else field.label,
        "variant_count": len(json.loads(row["variants"])),
        "created_at": datetime.fromisoformat(row["created_at"]),
        "started_at": _moment(row["started_at"]),
        "finished_at": _moment(row["finished_at"]),
    }
