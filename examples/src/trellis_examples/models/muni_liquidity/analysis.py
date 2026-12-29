"""The tables the liquidator's views draw, from a saved run."""

from datetime import date
from typing import Literal

import pandas as pd
import pyarrow as pa
from trellis import Row

from trellis_examples.compliance import CheckView
from trellis_examples.datasets.fields import Name, Spread, Usd, Weight, Years, Yield
from trellis_examples.datasets.munis import MuniSector, State
from trellis_examples.models.muni_liquidity.tables import RULES, LotLiquidation, LotSale, Metrics, RungImpact
from trellis_examples.quant.ratings import Rating
from trellis_worker.analysis import SavedRun, tables, wide_metrics

CostStep = Literal["Tax if sold pro rata", "Tax avoided", "Trading cost"]
STEPS: dict[str, tuple[str, float]] = {"Tax if sold pro rata": ("pro_rata_tax_usd", 1.0), "Tax avoided": ("tax_avoided_usd", -1.0), "Trading cost": ("trading_cost_usd", 1.0)}


class ProposalView(LotSale):
    issuer_name: Name
    state: State
    sector: MuniSector
    rating: Rating
    coupon: Yield
    maturity_date: date
    ytw: Yield
    effective_duration: Years


class LotView(LotLiquidation):
    issuer_name: Name
    state: State
    rating: Rating
    effective_duration: Years
    share_sold: Weight


class RungView(RungImpact):
    weight_before: Weight
    weight_after: Weight


class CostView(Row):
    step: CostStep
    amount_usd: Usd


class AccountView(Row):
    """One client's withdrawal."""

    withdrawal_usd: Usd
    raised_usd: Usd
    overshoot_usd: Usd
    tax_usd: Usd
    trading_cost_usd: Usd
    total_cost_bps: Spread
    tax_avoided_usd: Usd
    short_gain_usd: Usd
    long_gain_usd: Usd
    rung_drift_pct: Weight
    duration_change: Years


def build_analysis_datasets(run: SavedRun) -> dict[str, pa.Table]:
    bonds = run.inputs["muni_universe"]
    described = ["bond_id", "issuer_name", "state", "sector", "rating", "coupon", "maturity_date", "ytw", "effective_duration"]
    lots = run.tables["lot_liquidation"].merge(bonds[["bond_id", "issuer_name", "state", "rating", "effective_duration"]], on="bond_id", how="left")
    lots["share_sold"] = lots["face_sold_usd"] / lots["face_before_usd"]
    rungs = run.tables["rung_impact"].copy()
    for when in ("before", "after"):
        totals = rungs.groupby("portfolio_id")[f"{when}_usd"].transform("sum")
        rungs[f"weight_{when}"] = (rungs[f"{when}_usd"] / totals).where(totals > 0, 0.0)
    metrics = wide_metrics(run, Metrics)
    costs = pd.concat([metrics[["portfolio_id"]].assign(step=step, amount_usd=sign * metrics[column]) for step, (column, sign) in STEPS.items()], ignore_index=True)
    return tables(
        {
            "accounts": (AccountView, metrics),
            "proposals": (ProposalView, run.tables["proposals"].merge(bonds[described], on="bond_id", how="left")),
            "lot_liquidation": (LotView, lots),
            "rung_impact": (RungView, rungs),
            "cost_bridge": (CostView, costs),
            "compliance": (CheckView, RULES.view(run.tables["compliance"])),
        }
    )
