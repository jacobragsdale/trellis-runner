"""The tables the ladder's views draw, from a saved run. Every step is a join or a column operation, so a thousand
clients and eight thousand purchases take milliseconds."""

from datetime import date
from typing import Annotated, Literal

import numpy as np
import pandas as pd
import pyarrow as pa
from pydantic import Field
from trellis import Format, Row

from trellis_examples.compliance import CheckView
from trellis_examples.datasets.fields import Name, Points, Usd, Weight, Years, Yield
from trellis_examples.datasets.munis import MuniSector, State
from trellis_examples.models.muni_ladder.tables import RULES, LadderRung, LadderTrade, Mandate, Metrics
from trellis_examples.quant.ratings import Rating
from trellis_examples.rows import choices
from trellis_worker.analysis import SavedRun, first_reasons, tables, wide_metrics

Ladder = Literal["1-5Y", "1-7Y", "1-10Y", "2-12Y", "Other"]
LADDERS: tuple[str, ...] = choices(Ladder)
CashBand = Literal["Under $500k", "$500k-$1M", "$1M-$2M", "Over $2M"]
CASH_BANDS: tuple[str, ...] = choices(CashBand)
TaxBand = Literal["Under 40% tax", "40% to 50%", "50% and over"]
TAX_BANDS: tuple[str, ...] = choices(TaxBand)


class ProposalView(LadderTrade):
    weight: Weight
    """The purchase's share of what was invested for the client."""
    in_state: bool
    """The client's own state exempts its interest."""
    mandate: Mandate
    home_state: State
    ladder: Ladder
    issuer_name: Name
    state: State
    """The state the bond is from."""
    sector: MuniSector
    rating: Rating
    amt: bool
    coupon: Yield
    maturity_date: date
    call_date: date | None
    ytw: Yield
    effective_duration: Years
    cushion_pts: Points
    """How far the price is above the de minimis line."""


class RungView(LadderRung):
    weight: Weight
    """The rung's share of what was invested for the client."""
    mandate: Mandate
    ladder: Ladder
    drift_pct: Weight
    """How far the rung is from its target, as a part of it."""


class ClientView(Row):
    """One client: what it asked for, and the ladder it got."""

    status: Literal["accepted", "rejected"]
    reason: str | None
    """Why a rejected client has no ladder."""
    home_state: State
    mandate: Mandate
    ladder: Ladder
    cash_band: CashBand
    cash_usd: Usd
    combined_rate: Annotated[float, Field(ge=0, le=1), Format("pct", 1)]
    """Federal, net-investment and state tax together, on a taxable bond's income."""
    tax_band: TaxBand
    amt_sensitive: bool
    invested_usd: Usd | None
    invested_pct: Weight | None
    tey: Yield | None
    ytw: Yield | None
    effective_duration: Years | None
    in_state_pct: Weight | None
    max_rung_drift_pct: Weight | None
    positions: Annotated[float, Format("number", 0)] | None
    annual_income_usd: Usd | None


def build_analysis_datasets(run: SavedRun) -> dict[str, pa.Table]:
    clients = _clients(run.inputs["portfolios"])
    bonds = run.inputs["muni_universe"]
    bonds = bonds.assign(cushion_pts=bonds["price"] - bonds["de_minimis_price"])
    joined = ["bond_id", "issuer_name", "state", "sector", "rating", "amt", "coupon", "maturity_date", "call_date", "ytw", "effective_duration", "cushion_pts"]
    kept = clients[["portfolio_id", "mandate", "home_state", "ladder"]]
    proposals = run.tables["proposals"].merge(bonds[joined], on="bond_id", how="left").merge(kept, on="portfolio_id", how="left")
    proposals["weight"] = _share(proposals, "net_money_usd")
    proposals["in_state"] = proposals["state"].astype("str") == proposals["home_state"].astype("str")
    rungs = run.tables["ladder_rungs"].merge(kept, on="portfolio_id", how="left")
    rungs["weight"] = _share(rungs, "filled_usd")
    rungs["drift_pct"] = rungs["filled_usd"] / rungs["target_usd"] - 1.0
    summary = clients.merge(run.portfolios[["portfolio_id", "status"]], on="portfolio_id").merge(wide_metrics(run, Metrics, ClientView), on="portfolio_id", how="left")
    summary["reason"] = summary["portfolio_id"].map(first_reasons(run))
    return tables(
        {
            "clients": (ClientView, summary),
            "proposals": (ProposalView, proposals),
            "ladder_rungs": (RungView, rungs),
            "compliance": (CheckView, RULES.view(run.tables["compliance"])),
        }
    )


def _share(frame: pd.DataFrame, column: str) -> pd.Series:
    """Each row's part of its client's total."""
    return frame[column] / frame.groupby("portfolio_id", observed=True)[column].transform("sum")


def _clients(listing: pd.DataFrame) -> pd.DataFrame:
    ladder = listing["first_rung"].astype(str) + "-" + listing["last_rung"].astype(str) + "Y"
    cash, rate = listing["cash_usd"], listing["federal_rate"] + listing["niit_rate"] + listing["state_rate"]
    return listing.assign(
        ladder=ladder.where(ladder.isin(LADDERS), "Other"),
        cash_band=np.select([cash < 5e5, cash < 1e6, cash < 2e6], CASH_BANDS[:3], CASH_BANDS[3]),
        combined_rate=rate,
        tax_band=np.select([rate < 0.4, rate < 0.5], TAX_BANDS[:2], TAX_BANDS[2]),
    )
