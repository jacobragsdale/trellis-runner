"""The app's rows as the API returns them, and what a finished run is worth recording: its status, counts and headline
numbers, so a list of runs opens no snapshot."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import Field, JsonValue

from trellis_worker.registry import StudioModel
from trellis_worker.results import rollups
from trellis_worker.results.schemas import Answer, DatasetInfo, KpiValue, RejectionReason, RuleSummary, RunPlan, RunStatus
from trellis_worker.results.snapshots import Everyone, Snapshots, all_checks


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
