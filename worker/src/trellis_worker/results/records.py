"""Compute summary fields once when publishing a run."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

import pandas as pd
import pyarrow as pa
import trellis
from pydantic import JsonValue

from trellis_worker.analysis import SavedTables
from trellis_worker.registry import RegisteredModel
from trellis_worker.results import rollups
from trellis_worker.results.schemas import Answer, DatasetInfo, KpiValue, PortfolioResult, RejectionReason, RuleSummary, RunPlan, RunStatus


@dataclass(frozen=True)
class AllPortfolios:
    """Analysis inputs with rejected portfolios included for compliance reporting."""

    inputs: SavedTables
    tables: SavedTables
    metrics: pd.DataFrame
    portfolios: pd.DataFrame
    reasons: pd.DataFrame


class RunResults(Answer):
    compliance_summary: list[RuleSummary]
    plan: RunPlan | None
    top_rejection_reasons: list[RejectionReason]
    available_datasets: list[DatasetInfo]


class Summary(Answer):
    params: Mapping[str, JsonValue]
    portfolio_count: int
    accepted_count: int
    rejected_count: int
    fault_count: int
    proposal_count: int
    gross_notional_usd: float
    kpis: list[KpiValue]


class Report(Answer):
    status: RunStatus
    snapshot_id: str
    summary: Summary
    details: RunResults


def status_of(accepted: int, rejected: int, faults: int) -> RunStatus:
    """A run that accepted nobody is `Failed` only when the model's code raised; turned down by its rules, it is `Rejected`,
    and has tables to say why."""
    if accepted == 0:
        return "Failed" if faults else "Rejected"
    return "Partial" if rejected or faults else "Completed"


def report(model: RegisteredModel, params: Mapping[str, JsonValue], run: trellis.OpenedRun, tables: Mapping[str, pa.Table], portfolios: list[PortfolioResult]) -> Report:
    spec = model.spec
    trades = tables[spec.blotter.dataset]
    counts = Counter(row.status for row in portfolios)
    compliance: list[RuleSummary] = []
    if panel := rollups.compliance_panel(spec):
        checks = tables[panel.dataset]
        if counts["accepted"] != len(portfolios):
            all_rows = AllPortfolios(run.inputs, run.all, run.metrics, run.portfolios, run.reasons)
            checks = model.module.build_analysis_datasets(all_rows)[panel.dataset]
        compliance = rollups.rule_summaries(panel, cast("pd.DataFrame", checks.to_pandas()))
    return Report(
        status=status_of(counts["accepted"], counts["rejected"], counts["fault"]),
        snapshot_id=run.info.run_id,
        summary=Summary(
            params=params,
            portfolio_count=len(portfolios),
            accepted_count=counts["accepted"],
            rejected_count=counts["rejected"],
            fault_count=counts["fault"],
            proposal_count=trades.num_rows,
            gross_notional_usd=float(trades["face_usd"].to_numpy().sum()),
            kpis=rollups.kpi_values(spec, params, rollups.accepted_metrics(model, run), rollups.group_metrics(run)),
        ),
        details=RunResults(
            compliance_summary=compliance,
            plan=rollups.run_plan(run.info.plan),
            top_rejection_reasons=rollups.rejection_reasons(run.reasons),
            available_datasets=[DatasetInfo(name=dataset.name, title=dataset.title, row_count=tables[dataset.name].num_rows) for dataset in spec.datasets],
        ),
    )
