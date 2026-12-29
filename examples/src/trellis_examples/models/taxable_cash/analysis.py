"""The tables the cash investor's views draw, from a saved run."""

from typing import Literal

import pandas as pd
import pyarrow as pa
from trellis import Id, Row

from trellis_examples.compliance import CheckView
from trellis_examples.datasets.fields import Name, Ratio, Spread, Usd, Years, Yield
from trellis_examples.models.taxable_cash.tables import RULES, CashTrade, Metrics
from trellis_examples.rows import choices
from trellis_examples.taxable import BondView, with_bonds
from trellis_examples.taxable_views import KrdView, SectorView, krd_view, sector_view
from trellis_worker.analysis import SavedRun, tables, wide_metrics

ReturnPart = Literal["Yield", "Roll-down", "Expected loss", "Buying cost"]
PARTS: tuple[str, ...] = choices(ReturnPart)


class ProposalView(CashTrade, BondView):
    pass


class ReturnView(Row):
    """One part of what a purchase returns over a year."""

    bond_id: Id
    sleeve: Literal["Treasury", "Agency", "MBS", "IG", "HY"]
    part: ReturnPart
    amount_usd: Usd


class AccountView(Row):
    benchmark_name: Name
    account_usd: Usd
    invested_usd: Usd
    cash_left_usd: Usd
    purchase_yield: Yield
    purchase_oas: Spread
    purchase_roll_down: Yield
    expected_return: Yield
    tracking_error_before: Spread
    tracking_error: Spread
    duration_gap: Years
    dts_ratio: Ratio


def build_analysis_datasets(run: SavedRun) -> dict[str, pa.Table]:
    universe = run.inputs["taxable_universe"]
    proposals = with_bonds(run.tables["proposals"], universe)
    accounts = (
        wide_metrics(run, Metrics).merge(run.inputs["cash_portfolios"], on="portfolio_id").merge(run.inputs["benchmarks"][["benchmark_id", "benchmark_name"]], on="benchmark_id")
    )
    return tables(
        {
            "accounts": (AccountView, accounts),
            "proposals": (ProposalView, proposals),
            "return_parts": (ReturnView, _return_parts(run.tables["proposals"], universe)),
            "krd_profile": (KrdView, krd_view(run.tables["krd_profile"])),
            "sector_allocation": (SectorView, sector_view(run.tables["sector_allocation"])),
            "compliance": (CheckView, RULES.view(run.tables["compliance"])),
        }
    )


def _return_parts(trades: pd.DataFrame, universe: pd.DataFrame) -> pd.DataFrame:
    """Each purchase's expected return over a year, in dollars and in parts that add up to it."""
    found = trades.merge(universe[["bond_id", "sleeve", "ytm", "roll_down_12m", "expected_loss_12m"]], on="bond_id", how="left")
    money = found["net_money_usd"]
    parts = {"Yield": money * found["ytm"], "Roll-down": money * found["roll_down_12m"], "Expected loss": -money * found["expected_loss_12m"], "Buying cost": -found["cost_usd"]}
    return pd.concat([found[["portfolio_id", "bond_id", "sleeve"]].assign(part=part, amount_usd=amount) for part, amount in parts.items()], ignore_index=True)
