"""The tables the new-money views draw, from a saved run."""

from typing import Literal

import pandas as pd
import pyarrow as pa
from trellis import Id, Row

from trellis_examples.compliance import CheckView
from trellis_examples.datasets.fields import Factor, Name, Ratio, Spread, Usd, Weight, Years, Yield
from trellis_examples.insurance_views import AlmView, Designation, RbcView, alm_view, designations, rbc_view
from trellis_examples.models.ins_new_money.tables import RULES, Metrics, NewMoneyTrade
from trellis_examples.rows import choices
from trellis_examples.taxable import BondView, with_bonds
from trellis_worker.analysis import SavedRun, tables, wide_metrics

YieldPart = Literal["Book yield", "Expected loss", "Cost of capital"]
PARTS: tuple[str, ...] = choices(YieldPart)


class ProposalView(NewMoneyTrade, BondView):
    company_name: Name
    designation: Designation
    c1_factor: Factor


class YieldPartView(Row):
    """One part of a purchase's yearly income, after what it costs the insurer to hold."""

    bond_id: Id
    designation: Designation
    part: YieldPart
    amount_usd: Usd


class InsurerView(Row):
    company_name: Name
    premium_usd: Usd
    invested_usd: Usd
    book_yield: Yield
    crediting_rate: Yield
    spread_over_crediting: Spread
    capital_adjusted_yield: Yield
    new_c1_usd: Usd
    new_c1_pct: Factor
    return_on_capital: Weight
    naic2_pct: Weight
    account_yield_before: Yield
    account_yield: Yield
    c1_budget_used: Weight
    surplus_to_c1: Ratio
    duration_gap_before: Years
    duration_gap: Years


def build_analysis_datasets(run: SavedRun) -> dict[str, pa.Table]:
    universe = run.inputs["taxable_universe"]
    accounts = run.inputs["inflow_accounts"]
    trades = with_bonds(run.tables["proposals"].drop(columns="naic"), universe, (*BondView.model_fields, "c1_factor")).merge(
        accounts[["portfolio_id", "company_name"]], on="portfolio_id"
    )
    trades = trades.assign(designation=designations(trades["naic"]))
    return tables(
        {
            "insurers": (InsurerView, wide_metrics(run, Metrics).merge(accounts.drop(columns="premium_usd"), on="portfolio_id")),
            "proposals": (ProposalView, trades),
            "yield_parts": (YieldPartView, _yield_parts(trades, universe)),
            "rbc_breakdown": (RbcView, rbc_view(run.tables["rbc_breakdown"])),
            "alm_profile": (AlmView, alm_view(run.tables["alm_profile"])),
            "compliance": (CheckView, RULES.view(run.tables["compliance"])),
        }
    )


def _yield_parts(trades: pd.DataFrame, universe: pd.DataFrame) -> pd.DataFrame:
    found = trades.merge(universe[["bond_id", "expected_loss_12m"]], on="bond_id", how="left")
    booked = found["face_usd"] * found["limit_price"] / 100.0
    loss = booked * found["expected_loss_12m"]
    capital = booked * (found["book_yield"] - found["expected_loss_12m"] - found["capital_adjusted_yield"])
    amounts = zip(PARTS, (booked * found["book_yield"], -loss, -capital), strict=True)
    return pd.concat([found[["portfolio_id", "bond_id", "designation"]].assign(part=part, amount_usd=amount) for part, amount in amounts], ignore_index=True)
