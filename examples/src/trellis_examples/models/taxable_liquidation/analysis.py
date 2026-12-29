"""The tables the liquidator's views draw, from a saved run."""

from typing import Literal

import pandas as pd
import pyarrow as pa
from trellis import Id, Row

from trellis_examples.compliance import CheckView
from trellis_examples.datasets.fields import Count, Dts, Name, Spread, Usd, Weight, Years
from trellis_examples.datasets.taxables import Sector
from trellis_examples.models.taxable_liquidation.tables import RULES, ExitSlice, ExitTrade, Metrics, ShockDay, Urgency
from trellis_examples.quant.ratings import Rating
from trellis_examples.rows import choices
from trellis_examples.taxable import BondView, with_bonds
from trellis_worker.analysis import SavedRun, tables, wide_metrics

CostPart = Literal["Bid-ask spread", "Market impact"]
PARTS: tuple[str, ...] = choices(CostPart)


class ProposalView(ExitTrade, BondView):
    prior_rating: Rating
    cost_pct: Spread
    """The spread and the impact, as a share of what is sold."""
    volume_days: Years
    """The exit's size in days of the bond's average volume."""


class SliceView(ExitSlice):
    issuer_name: Name
    sector: Sector


class ShockView(ShockDay):
    dts_left: Weight
    """The credit risk left, as a share of where the account began."""


class CostView(Row):
    """One part of what an exit costs."""

    bond_id: Id
    issuer_name: Name
    urgency: Urgency
    part: CostPart
    amount_usd: Usd


class AccountView(Row):
    account_usd: Usd
    exit_usd: Usd
    exit_weight: Weight
    """What is sold, as a share of the account."""
    proceeds_usd: Usd
    cost_pct: Spread
    average_day: Years
    last_day: Count
    dts_before: Dts
    dts_after: Dts
    spread_duration_before: Years
    spread_duration_after: Years
    worst_dts_drop: Weight
    exits: Count


def build_analysis_datasets(run: SavedRun) -> dict[str, pa.Table]:
    universe = run.inputs["taxable_universe"]
    proposals = with_bonds(run.tables["proposals"], universe, (*BondView.model_fields, "prior_rating", "adv_usd"))
    proposals = proposals.assign(
        cost_pct=(proposals["cost_usd"] + proposals["impact_usd"]) / (proposals["net_money_usd"] + proposals["cost_usd"]), volume_days=proposals["face_usd"] / proposals["adv_usd"]
    )
    accounts = wide_metrics(run, Metrics)
    accounts = accounts.assign(exit_weight=accounts["exit_usd"] / accounts["account_usd"], last_day=accounts["last_day"].astype("int64"), exits=accounts["exits"].astype("int64"))
    shocks = run.tables["risk_shock"].merge(accounts[["portfolio_id", "dts_before"]], on="portfolio_id")
    parts = [proposals.assign(part=part, amount_usd=proposals[column]) for part, column in zip(PARTS, ("cost_usd", "impact_usd"), strict=True)]
    return tables(
        {
            "accounts": (AccountView, accounts),
            "proposals": (ProposalView, proposals),
            "exit_schedule": (SliceView, with_bonds(run.tables["exit_schedule"], universe, ("issuer_name", "sector"))),
            "exit_costs": (CostView, pd.concat(parts, ignore_index=True)),
            "risk_shock": (ShockView, shocks.assign(dts_left=shocks["dts"] / shocks["dts_before"])),
            "compliance": (CheckView, RULES.view(run.tables["compliance"])),
        }
    )
