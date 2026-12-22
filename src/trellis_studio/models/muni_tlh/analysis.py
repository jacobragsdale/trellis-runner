"""The tables the harvester's views draw, from a saved run."""

from datetime import date
from typing import Literal

import pandas as pd
import pyarrow as pa
from trellis import Row

from trellis_studio.analysis import SavedRun, tables, wide_metrics
from trellis_studio.compliance import CheckView
from trellis_studio.datasets.fields import Name, Usd, Weight, Years, Yield
from trellis_studio.datasets.munis import MuniSector, State
from trellis_studio.models.muni_tlh.tables import RULES, HarvestPair, HarvestTrade, LotImpact, Metrics
from trellis_studio.quant.ratings import Rating

BridgeStep = Literal["Tax saved this year", "Losses carried forward", "Trading cost"]
BRIDGE: dict[str, tuple[str, float]] = {"Tax saved this year": ("tax_saved_usd", 1.0), "Losses carried forward": ("carried_value_usd", 1.0), "Trading cost": ("cost_usd", -1.0)}


class ProposalView(HarvestTrade):
    issuer_name: Name
    state: State
    sector: MuniSector
    rating: Rating
    coupon: Yield
    maturity_date: date
    ytw: Yield
    effective_duration: Years


class PairView(HarvestPair):
    sold_issuer: Name
    bought_issuer: Name
    sold_state: State
    bought_state: State
    sold_rating: Rating
    bought_rating: Rating
    net_benefit_usd: Usd
    """The tax the pair saves, less both trades' cost."""


class LotView(LotImpact):
    issuer_name: Name
    state: State
    rating: Rating
    acquired_date: date
    effective_duration: Years


class BridgeView(Row):
    step: BridgeStep
    amount_usd: Usd


class AccountView(Row):
    """One client's harvest."""

    home_state: State
    account_usd: Usd
    tax_alpha_usd: Usd
    alpha_bps: Weight
    tax_saved_usd: Usd
    short_loss_usd: Usd
    long_loss_usd: Usd
    harvested_pct: Weight
    turnover_pct: Weight
    duration_change: Years


def build_analysis_datasets(run: SavedRun) -> dict[str, pa.Table]:
    bonds = run.inputs["muni_universe"]
    described = ["bond_id", "issuer_name", "state", "sector", "rating", "coupon", "maturity_date", "ytw", "effective_duration"]
    pairs = run.tables["harvest_pairs"]
    for side in ("sold", "bought"):
        names = {"bond_id": f"{side}_bond_id", "issuer_name": f"{side}_issuer", "state": f"{side}_state", "rating": f"{side}_rating"}
        pairs = pairs.merge(bonds[list(names)].rename(columns=names), on=f"{side}_bond_id", how="left")
    pairs["net_benefit_usd"] = pairs["tax_benefit_usd"] - pairs["cost_usd"]
    lots = run.tables["tax_lots_impact"].merge(run.inputs["tlh_lots"][["portfolio_id", "lot_id", "acquired_date"]], on=["portfolio_id", "lot_id"], how="left")
    metrics = wide_metrics(run, Metrics)
    bridge = pd.concat([metrics[["portfolio_id"]].assign(step=step, amount_usd=sign * metrics[column]) for step, (column, sign) in BRIDGE.items()], ignore_index=True)
    return tables(
        {
            "accounts": (AccountView, metrics.merge(run.inputs["tlh_portfolios"][["portfolio_id", "home_state"]], on="portfolio_id")),
            "proposals": (ProposalView, run.tables["proposals"].merge(bonds[described], on="bond_id", how="left")),
            "harvest_pairs": (PairView, pairs),
            "tax_lots_impact": (LotView, lots.merge(bonds[["bond_id", "issuer_name", "state", "rating", "effective_duration"]], on="bond_id", how="left")),
            "alpha_bridge": (BridgeView, bridge),
            "compliance": (CheckView, RULES.view(run.tables["compliance"])),
        }
    )
