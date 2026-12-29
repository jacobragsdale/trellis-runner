"""The taxable universe as arrays, what a portfolio of it measures, and the trades and profiles every taxable model
returns. Pure, since the models import it."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Self

import numpy as np
import pandas as pd
from numpy.typing import NDArray
from pydantic import Field
from trellis import Id, Reject, Row

from trellis_examples.datasets.fields import Dts, Name, Spread, Usd, Weight, Years, Yield
from trellis_examples.datasets.taxables import SECTORS, CreditStatus, Sector, Sleeve
from trellis_examples.quant.keyrates import KEY_RATES, KRD_COLUMNS, KeyRate, krd_matrix, tracking_error
from trellis_examples.quant.ratings import SCORE, Naic, Rating
from trellis_examples.quant.trading import Trades
from trellis_examples.rows import records

type Floats = NDArray[np.float64]
type Flags = NDArray[np.bool_]
type Texts = NDArray[np.object_]

MILLION = 1e6


class Holding(Row):
    """What a portfolio holds of one bond."""

    portfolio_id: Id
    bond_id: Id
    face_usd: Annotated[Usd, Field(gt=0)]


@dataclass(frozen=True)
class Bonds:
    """The universe in one order. Every rate and weight is a fraction."""

    ids: Texts
    issuer: Texts
    sector: Texts
    sleeve: Texts
    status: Texts
    naic: Texts
    score: Floats
    years: Floats
    price: Floats
    accrued: Floats
    ytm: Floats
    oas: Floats
    roll: Floats
    loss: Floats
    duration: Floats
    krd: Floats
    """A row per bond and a column per key rate."""
    spread_duration: Floats
    dts: Floats
    half_spread: Floats
    """What crossing half the bid-ask spread costs, as a fraction of price."""
    c1: Floats
    adv: Floats
    inventory: Floats

    @classmethod
    def of(cls, universe: pd.DataFrame) -> Self:
        bonds = universe.sort_values("bond_id", ignore_index=True)

        def text(column: str) -> Texts:
            return bonds[column].astype(str).to_numpy(dtype=object)

        def floats(column: str) -> Floats:
            return bonds[column].to_numpy(dtype=np.float64)

        return cls(
            ids=text("bond_id"),
            issuer=text("issuer_id"),
            sector=text("sector"),
            sleeve=text("sleeve"),
            status=text("credit_status"),
            naic=text("naic"),
            score=np.array([SCORE[rating] for rating in bonds["rating"].astype(str)], dtype=np.float64),
            years=floats("years"),
            price=floats("price"),
            accrued=floats("accrued"),
            ytm=floats("ytm"),
            oas=floats("oas"),
            roll=floats("roll_down_12m"),
            loss=floats("expected_loss_12m"),
            duration=floats("effective_duration"),
            krd=krd_matrix(bonds),
            spread_duration=floats("spread_duration"),
            dts=floats("dts"),
            half_spread=floats("bid_ask_bps"),
            c1=floats("c1_factor"),
            adv=floats("adv_usd"),
            inventory=floats("inventory_usd"),
        )

    @property
    def full_price(self) -> Floats:
        """What a dollar of face is worth, with accrued interest."""
        return (self.price + self.accrued) / 100.0

    @property
    def expected_return(self) -> Floats:
        """A year's return on an unchanged curve: yield, and roll-down, less expected credit loss."""
        return self.ytm + self.roll - self.loss

    @property
    def offer(self) -> Floats:
        return self.price * (1.0 + self.half_spread)

    @property
    def bid(self) -> Floats:
        return self.price * (1.0 - self.half_spread)

    @property
    def is_government(self) -> Flags:
        """Issuers no cap applies to: the Treasury, and the agencies."""
        return np.isin(self.sleeve, ["Treasury", "Agency", "MBS"])

    def places(self, bond_ids: Sequence[str] | pd.Series) -> NDArray[np.int64]:
        """Where each bond is. A portfolio that holds a bond the universe does not price is rejected."""
        found = {bond: place for place, bond in enumerate(self.ids)}
        if unknown := sorted({str(bond) for bond in bond_ids} - set(found)):
            msg = f"it holds {unknown}, which the universe does not price"
            raise Reject(msg)
        return np.array([found[str(bond)] for bond in bond_ids], dtype=np.int64)

    def held(self, holdings: pd.DataFrame) -> Floats:
        """The face held of every bond of the universe."""
        face = np.zeros(len(self.ids))
        np.add.at(face, self.places(holdings["bond_id"]), holdings["face_usd"].to_numpy(dtype=np.float64))
        return face


@dataclass(frozen=True)
class Exposure:
    """What a portfolio, or a benchmark, measures, per dollar of it."""

    krd: Floats
    dts: float
    ytm: float
    oas: float
    duration: float
    sectors: dict[str, float]

    @classmethod
    def of(cls, bonds: Bonds, face: Floats, total: float) -> Self:
        """The exposure of `face` of each bond in a portfolio worth `total`, the rest of which is cash."""
        weight = face * bonds.full_price / total
        return cls(
            krd=weight @ bonds.krd,
            dts=float(weight @ bonds.dts),
            ytm=float(weight @ bonds.ytm),
            oas=float(weight @ bonds.oas),
            duration=float(weight @ bonds.duration),
            sectors={sector: float(weight[bonds.sector == sector].sum()) for sector in SECTORS},
        )

    def tracking_error(self, benchmark: Exposure) -> float:
        return tracking_error(self.krd - benchmark.krd)


def benchmark_exposures(benchmarks: pd.DataFrame, sectors: pd.DataFrame) -> dict[str, Exposure]:
    """Each benchmark's exposure, by its id."""
    weights: dict[str, dict[str, float]] = {}
    for row in records(sectors):
        weights.setdefault(row.text("benchmark_id"), {})[row.text("sector")] = row.number("weight")
    return {
        row.text("benchmark_id"): Exposure(
            krd=np.array([row.number(column) for column in KRD_COLUMNS]),
            dts=row.number("dts"),
            ytm=row.number("ytm"),
            oas=row.number("oas"),
            duration=row.number("effective_duration"),
            sectors={sector: weights.get(row.text("benchmark_id"), {}).get(sector, 0.0) for sector in SECTORS},
        )
        for row in records(benchmarks)
    }


# what every taxable model returns


class KrdPoint(Row):
    """A portfolio's exposure at one key rate, beside its target's."""

    tenor: KeyRate
    target: Years
    before: Years
    after: Years


class SectorWeight(Row):
    sector: Sector
    target: Weight
    before: Weight
    after: Weight


def krd_profile(target: Floats, before: Floats, after: Floats) -> pd.DataFrame:
    return pd.DataFrame({"tenor": KEY_RATES, "target": target, "before": before, "after": after})


def sector_weights(target: Exposure, before: Exposure, after: Exposure) -> pd.DataFrame:
    columns = {name: [exposure.sectors[sector] for sector in SECTORS] for name, exposure in (("target", target), ("before", before), ("after", after))}
    found = pd.DataFrame({"sector": SECTORS, **columns})
    return found[(found[["target", "before", "after"]].abs() > 1e-12).any(axis=1)].reset_index(drop=True)


def trade_frame(portfolio_id: str, bonds: Bonds, trades: Trades, lot: float, *, buy_spread: Floats | None = None) -> tuple[pd.DataFrame, NDArray[np.int64]]:
    """The `Trade` columns of every trade, sales first, and each one's place in `bonds`, for a model's own columns.
    `buy_spread` is what a purchase pays over the price, where that is not half the bid-ask spread."""
    paid = bonds.half_spread if buy_spread is None else buy_spread
    sold, bought = np.flatnonzero(trades.sold), np.flatnonzero(trades.bought)
    place = np.concatenate([sold, bought])
    face = np.concatenate([trades.sold[sold], trades.bought[bought]]) * lot
    is_sale = np.arange(len(place)) < len(sold)
    limit = np.where(is_sale, bonds.bid[place], bonds.price[place] * (1.0 + paid[place]))
    side = np.where(is_sale, "Sell", "Buy")
    found = pd.DataFrame(
        {
            "proposal_id": [f"{portfolio_id}:{bond}:{way[0]}" for bond, way in zip(bonds.ids[place], side, strict=True)],
            "side": side,
            "bond_id": bonds.ids[place],
            "face_usd": face,
            "limit_price": limit,
            "net_money_usd": face * (limit + bonds.accrued[place]) / 100.0,
            "cost_usd": face * bonds.price[place] / 100.0 * np.where(is_sale, bonds.half_spread[place], paid[place]),
        }
    )
    return found, place


# what a view shows of a bond


class BondView(Row):
    """The universe's columns a view joins to a trade or a position."""

    issuer_name: Name
    sector: Sector
    sleeve: Sleeve
    rating: Rating
    naic: Naic
    credit_status: CreditStatus
    coupon: Yield
    maturity_date: date
    ytm: Yield
    oas: Spread
    effective_duration: Years
    dts: Dts


def with_bonds(frame: pd.DataFrame, universe: pd.DataFrame, columns: Sequence[str] = tuple(BondView.model_fields)) -> pd.DataFrame:
    """`frame` with each row's bond described, by its `bond_id`."""
    return frame.merge(universe[["bond_id", *columns]], on="bond_id", how="left", validate="many_to_one")
