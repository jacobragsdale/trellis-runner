"""Looking into one saved run: each portfolio's outcome, what a stateful model had left when a portfolio's turn came, and the
whole run as a JSON file small enough to open."""

import dataclasses
from pathlib import Path

import pandas as pd
import trellis
from fi_core import logs
from pydantic import JsonValue, TypeAdapter

from trellis_worker.registry import RegisteredModel
from trellis_worker.results import rollups
from trellis_worker.results.rollups import plain
from trellis_worker.results.schemas import Answer, PortfolioResult, PortfolioStatus, SharedResource, StateBefore

SAVED_ROWS = 200
"""The rows of each table a snapshot's JSON holds; its Arrow stream and CSV hold them all."""
_JSON = TypeAdapter(JsonValue)


# portfolios


def portfolio_results(model: RegisteredModel, run: trellis.OpenedRun, trades: pd.DataFrame) -> list[PortfolioResult]:
    """Every portfolio of the run, in its order."""
    reasons: dict[str, list[str]] = {}
    for portfolio, reason in zip(run.reasons["portfolio_id"].astype(str), run.reasons["reason"].astype(str), strict=True):
        reasons.setdefault(portfolio, []).append(reason)
    metrics: dict[str, dict[str, float | None]] = {}
    values = zip(run.metrics["portfolio_id"].astype(str).tolist(), run.metrics["metric"].astype(str).tolist(), run.metrics["value"].tolist(), strict=True)
    for portfolio, metric, value in values:
        metrics.setdefault(portfolio, {})[metric] = rollups.finite(value)
    totals = trades.groupby("portfolio_id", observed=True)["face_usd"].agg(["size", "sum"])
    counted = {str(portfolio): (int(size), float(face)) for portfolio, size, face in totals.itertuples(name=None)}
    declared = model.trellis.metrics
    names = [] if declared is None else list(declared.model_fields)
    found = []
    outcomes = zip(run.portfolios["portfolio_id"].astype(str).tolist(), run.portfolios["status"].astype(str).tolist(), run.portfolios["seconds"].tolist(), strict=True)
    for portfolio, status, seconds in outcomes:
        why, (count, face) = reasons.get(portfolio, []), counted.get(portfolio, (0, 0.0))
        outcome: PortfolioStatus = "accepted" if status == "accepted" else "fault" if rollups.is_fault(why) else "rejected"
        reported = metrics.get(portfolio, {})
        found.append(
            PortfolioResult(
                portfolio_id=portfolio,
                status=outcome,
                is_fault=outcome == "fault",
                reasons=why,
                metrics={name: reported.get(name) for name in names} if reported else {},
                proposal_count=count,
                gross_face_usd=face,
                seconds=float(seconds),
            )
        )
    return found


def states_before(model: RegisteredModel, run: trellis.OpenedRun, run_id: int, path: Path) -> dict[str, dict[str, object]]:
    """Each planned group shares one entry state. Portfolios rejected before planning have none."""
    plan = run.info.plan
    if plan is None:
        return {}
    accepted = set(run.portfolios.loc[run.portfolios["status"] == "accepted", "portfolio_id"].astype(str))
    waves = plan.steps if plan.kind == "series" else (plan,)
    states: dict[str, dict[str, object]] = {}
    initial: dict[str, float] | None = None
    for number, wave in enumerate(waves, 1):
        for step in wave.leaves():
            members = step.portfolios()
            try:
                state = trellis.state_before(model.trellis, str(path), portfolio_id=members[0], env_file=None)
            finally:
                logs.unbind("run_id", "model")
            resources = model.resources(run, state)
            if initial is None:
                initial = {one.id: one.amount for one in resources}
            entry = StateBefore(
                run_id=run_id,
                portfolio_id=members[0],
                wave=number,
                group_id=step.id if step.kind == "group" else None,
                decided_before=[p for leaf in plan.predecessors(step) for p in leaf.portfolios() if p in accepted],
                resources=[SharedResource(id=one.id, label=one.label, unit=one.unit, at_start=initial.get(one.id, one.amount), left=one.amount) for one in resources],
                state=_as_json(state),
            ).model_dump(mode="json")
            for member in members:
                states[member] = dict(entry, portfolio_id=member)
    return states


def _as_json(state: object) -> JsonValue:
    """A state object, which is the model's own class, as JSON."""
    held = dataclasses.asdict(state) if dataclasses.is_dataclass(state) and not isinstance(state, type) else state
    return _JSON.validate_json(TypeAdapter(object).dump_json(held, fallback=str))


# the whole run as one file


class SavedTable(Answer):
    row_count: int
    truncated: bool
    """There are more rows than are here."""
    columns: list[str]
    rows: list[dict[str, JsonValue]]


class SnapshotFile(Answer):
    """A saved run as one JSON document: what was asked and what came of it, whole, and the first rows of every table."""

    manifest: JsonValue
    """Trellis' own record: the code, params, data sources and plan of the run."""
    inputs: dict[str, SavedTable]
    results: dict[str, SavedTable]
    """Every table the model returned, for accepted and rejected portfolios alike."""
    portfolios: SavedTable
    reasons: SavedTable


def snapshot_file(run: trellis.OpenedRun) -> SnapshotFile:
    return SnapshotFile(
        manifest=run.info.model_dump(mode="json"),
        inputs={name: _saved_table(frame) for name, frame in run.inputs.items()},
        results={name: _saved_table(run.all[name]) for name in run.all},
        portfolios=_saved_table(run.portfolios),
        reasons=_saved_table(run.reasons),
    )


def _saved_table(frame: pd.DataFrame) -> SavedTable:
    columns = [str(name) for name in frame.columns]
    rows = [{name: plain(value) for name, value in zip(columns, values, strict=True)} for values in frame.head(SAVED_ROWS).itertuples(index=False, name=None)]
    return SavedTable(row_count=len(frame), truncated=len(frame) > SAVED_ROWS, columns=columns, rows=rows)
