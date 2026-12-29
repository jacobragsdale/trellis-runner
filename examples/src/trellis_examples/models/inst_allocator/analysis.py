"""The tables the allocator's views draw, from a saved run."""

import numpy as np
import pandas as pd
import pyarrow as pa
from trellis import Id, Row

from trellis_examples.compliance import CheckView
from trellis_examples.datasets.fields import Name, Ratio, Spread, Usd, Weight, Years, Yield
from trellis_examples.datasets.taxables import Sector, Sleeve
from trellis_examples.models.inst_allocator.tables import RULES, AllocationTrade, InventoryFill, Metrics
from trellis_examples.quant.ratings import Rating
from trellis_examples.taxable import BondView, with_bonds
from trellis_examples.taxable_views import KrdView, SectorView, krd_view, sector_view
from trellis_worker.analysis import SavedRun, tables, wide_metrics


class ProposalView(AllocationTrade, BondView):
    mandate_name: Name


class FillView(InventoryFill):
    mandate_name: Name
    issuer_name: Name
    sleeve: Sleeve
    offered_usd: Usd
    short_usd: Usd
    """What the account asked for and did not get."""


class OfferView(Row):
    """One dealer offer, and what the whole run made of it."""

    bond_id: Id
    issuer_name: Name
    sector: Sector
    sleeve: Sleeve
    rating: Rating
    oas: Spread
    concession_bps: Spread
    offered_usd: Usd
    asked_usd: Usd
    taken_usd: Usd
    left_usd: Usd
    cover: Ratio
    """What the accounts asked for, as a multiple of what was offered. Over 1, it was scarce."""


class AccountView(Row):
    mandate_name: Name
    benchmark_name: Name
    wave: int
    account_usd: Usd
    asked_usd: Usd
    bought_usd: Usd
    sold_usd: Usd
    fill_ratio: Weight
    turnover_pct: Weight
    net_gain_bps: Spread
    return_after: Yield
    tracking_error_before: Spread
    tracking_error: Spread
    dts_ratio_before: Ratio
    dts_ratio: Ratio
    duration_gap: Years


def build_analysis_datasets(run: SavedRun) -> dict[str, pa.Table]:
    universe = run.inputs["taxable_universe"]
    mandates = run.inputs["inst_mandates"].merge(run.inputs["benchmarks"][["benchmark_id", "benchmark_name"]], on="benchmark_id")
    names = mandates[["portfolio_id", "mandate_name"]]
    accounts = wide_metrics(run, Metrics).merge(mandates, on="portfolio_id")
    accounts["wave"] = accounts["wave"].astype("int64")
    fills = (
        with_bonds(run.tables["inventory_fills"], universe, ("issuer_name", "sleeve"))
        .merge(names, on="portfolio_id")
        .merge(run.inputs["dealer_offers"][["bond_id", "offered_usd"]], on="bond_id")
    )
    return tables(
        {
            "accounts": (AccountView, accounts),
            "proposals": (ProposalView, with_bonds(run.tables["proposals"], universe).merge(names, on="portfolio_id")),
            "inventory_fills": (FillView, fills.assign(short_usd=(fills["asked_usd"] - fills["taken_usd"]).clip(lower=0.0)).sort_values(["wave", "portfolio_id", "bond_id"])),
            "offers": (OfferView, _offers(run, fills, universe)),
            "krd_profile": (KrdView, krd_view(run.tables["krd_profile"])),
            "sector_allocation": (SectorView, sector_view(run.tables["sector_allocation"])),
            "compliance": (CheckView, RULES.view(run.tables["compliance"])),
        },
        run_wide={"offers"},
    )


def _offers(run: SavedRun, fills: pd.DataFrame, universe: pd.DataFrame) -> pd.DataFrame:
    """Every offer, with what the accepted accounts asked for and took of it. An offer is not one account's, so its rows
    carry no portfolio."""
    totals = fills.groupby("bond_id", observed=True)[["asked_usd", "taken_usd"]].sum().reset_index()
    offers = with_bonds(run.inputs["dealer_offers"], universe, ("issuer_name", "sector", "sleeve", "rating", "oas")).merge(totals, on="bond_id", how="left")
    offers[["asked_usd", "taken_usd"]] = offers[["asked_usd", "taken_usd"]].fillna(0.0)
    return offers.assign(left_usd=offers["offered_usd"] - offers["taken_usd"], cover=np.divide(offers["asked_usd"], offers["offered_usd"])).sort_values(
        "cover", ascending=False, ignore_index=True
    )
