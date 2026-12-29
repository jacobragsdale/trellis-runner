"""The tables the hedger's views draw, from a saved run."""

from typing import Annotated, Literal

import pandas as pd
import pyarrow as pa
from pydantic import Field
from trellis import Format, Row

from trellis_examples.compliance import CheckView
from trellis_examples.datasets.fields import Name, Spread, Usd, Weight, Years, Yield
from trellis_examples.models.inst_ldi.tables import RULES, CashflowYear, HedgeTrade, LiabilityKrd, Metrics
from trellis_examples.rows import choices
from trellis_examples.taxable import BondView, with_bonds
from trellis_worker.analysis import SavedRun, tables, wide_metrics

Volatility = Annotated[float, Field(ge=0, le=1), Format("pct", 2)]
"""Points of funded status a year."""
HedgeStage = Literal["Before", "After", "Glide path"]
STAGES: tuple[str, ...] = choices(HedgeStage)


class ProposalView(HedgeTrade, BondView):
    plan_name: Name


class KrdView(LiabilityKrd):
    gap_before_usd: Usd
    gap_after_usd: Usd
    """The assets' dollar duration after the trades, less the target's."""


class CashflowView(CashflowYear):
    gap_usd: Usd
    """What the bonds pay less the benefits due, after the trades."""
    running_gap_usd: Usd
    """The gap added up from the first year."""


class GlideView(Row):
    """A plan's place on the glide path, or where it is before or after the trades."""

    plan_name: Name
    stage: HedgeStage
    funded_status: Weight
    hedge_ratio: Weight


class PlanView(Row):
    plan_name: Name
    assets_usd: Usd
    liabilities_usd: Usd
    funded_status: Weight
    matching_usd: Usd
    hedge_target: Weight
    hedge_ratio_before: Weight
    hedge_ratio: Weight
    surplus_duration_gap: Years
    funded_volatility_before: Volatility
    funded_volatility: Volatility
    curve_miss: Weight
    matching_yield_before: Yield
    matching_yield: Yield
    credit_carry: Spread
    credit_pct: Weight
    cash_cover: Weight
    turnover_pct: Weight


def build_analysis_datasets(run: SavedRun) -> dict[str, pa.Table]:
    names = run.inputs["pension_plans"][["portfolio_id", "plan_name"]]
    plans = wide_metrics(run, Metrics).merge(names, on="portfolio_id").sort_values("funded_status", ignore_index=True)
    krd = run.tables["liability_krd"]
    cash = run.tables["cashflow_match"].sort_values(["portfolio_id", "year"], ignore_index=True)
    cash = cash.assign(gap_usd=cash["after_usd"] - cash["benefit_usd"])
    stages = zip(STAGES, ("hedge_ratio_before", "hedge_ratio", "hedge_target"), strict=True)
    path = [plans[["portfolio_id", "plan_name", "funded_status"]].assign(stage=stage, hedge_ratio=plans[column]) for stage, column in stages]
    return tables(
        {
            "plans": (PlanView, plans),
            "proposals": (ProposalView, with_bonds(run.tables["proposals"], run.inputs["taxable_universe"]).merge(names, on="portfolio_id")),
            "liability_krd": (KrdView, krd.assign(gap_before_usd=krd["before_usd"] - krd["target_usd"], gap_after_usd=krd["after_usd"] - krd["target_usd"])),
            "cashflow_match": (CashflowView, cash.assign(running_gap_usd=cash.groupby("portfolio_id", observed=True)["gap_usd"].cumsum())),
            "glide_path": (GlideView, pd.concat(path, ignore_index=True)),
            "compliance": (CheckView, RULES.view(run.tables["compliance"])),
        }
    )
