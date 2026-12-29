"""The tables the rebalancer's views draw, from a saved run."""

from typing import Literal

import numpy as np
import pandas as pd
import pyarrow as pa
from trellis import Row

from trellis_examples.compliance import CheckView
from trellis_examples.datasets.fields import Name, Ratio, Spread, Usd, Weight, Years, Yield
from trellis_examples.models.taxable_rebalance.tables import RULES, Metrics, PositionAfter, RebalanceTrade
from trellis_examples.rows import choices
from trellis_examples.taxable import BondView, with_bonds
from trellis_examples.taxable_views import KrdView, SectorView, krd_view, sector_view
from trellis_worker.analysis import SavedRun, tables, wide_metrics

Change = Literal["Bought", "Added to", "Kept", "Trimmed", "Sold out"]
CHANGES: tuple[str, ...] = choices(Change)
BridgeStep = Literal["Return before", "Yield", "Roll-down", "Expected loss", "Trading cost"]
BRIDGE: dict[str, tuple[str, float]] = {
    "Return before": ("return_before", 1.0),
    "Yield": ("yield_change", 1.0),
    "Roll-down": ("roll_change", 1.0),
    "Expected loss": ("loss_change", -1.0),
    "Trading cost": ("cost_bps", -1.0),
}


class ProposalView(RebalanceTrade, BondView):
    pass


class PositionView(PositionAfter, BondView):
    change: Change
    change_usd: Usd
    weight_before: Weight
    weight_after: Weight
    expected_return: Yield


class BridgeView(Row):
    """One step from the return the account had to the one it has, in dollars a year."""

    step: BridgeStep
    amount_usd: Usd


class AccountView(Row):
    benchmark_name: Name
    account_usd: Usd
    return_before: Yield
    return_after: Yield
    net_gain_bps: Spread
    cost_bps: Spread
    improvement_bps: Spread
    turnover_pct: Weight
    tracking_error_before: Spread
    tracking_error: Spread
    duration_gap: Years
    dts_ratio_before: Ratio
    dts_ratio: Ratio


def build_analysis_datasets(run: SavedRun) -> dict[str, pa.Table]:
    universe = run.inputs["taxable_universe"]
    metrics = wide_metrics(run, Metrics)
    accounts = metrics.merge(run.inputs["rebalance_portfolios"], on="portfolio_id").merge(run.inputs["benchmarks"][["benchmark_id", "benchmark_name"]], on="benchmark_id")
    bridge = [metrics[["portfolio_id"]].assign(step=step, amount_usd=sign * metrics[column] * metrics["account_usd"]) for step, (column, sign) in BRIDGE.items()]
    return tables(
        {
            "accounts": (AccountView, accounts),
            "proposals": (ProposalView, with_bonds(run.tables["proposals"], universe)),
            "positions_after": (PositionView, _positions(run.tables["positions_after"], metrics, universe)),
            "return_bridge": (BridgeView, pd.concat(bridge, ignore_index=True)),
            "krd_profile": (KrdView, krd_view(run.tables["krd_profile"])),
            "sector_allocation": (SectorView, sector_view(run.tables["sector_allocation"])),
            "compliance": (CheckView, RULES.view(run.tables["compliance"])),
        }
    )


def _positions(positions: pd.DataFrame, metrics: pd.DataFrame, universe: pd.DataFrame) -> pd.DataFrame:
    found = with_bonds(positions, universe, (*BondView.model_fields, "roll_down_12m", "expected_loss_12m")).merge(metrics[["portfolio_id", "account_usd"]], on="portfolio_id")
    before, after = found["before_usd"], found["after_usd"]
    kinds = [before <= 0, after <= 0, after > before * (1 + 1e-9), after < before * (1 - 1e-9)]
    return found.assign(
        change=np.select(kinds, ["Bought", "Sold out", "Added to", "Trimmed"], "Kept"),
        change_usd=after - before,
        weight_before=before / found["account_usd"],
        weight_after=after / found["account_usd"],
        expected_return=found["ytm"] + found["roll_down_12m"] - found["expected_loss_12m"],
    )
