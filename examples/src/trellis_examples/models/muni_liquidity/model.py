"""Raises the cash a client is withdrawing from its muni lots, at the least cost: the tax on the gains it realizes, the
spread the sales pay, and the harm to the shape of the ladder that is left.

Tax makes the lots one problem, not many: a loss in one lot shelters a gain in another, short-term gains and long-term
ones net separately and then against each other, and the gains already realized this year count. A small integer program
weighs them together, in whole $5,000 pieces, and never leaves a lot too small to sell well later."""

import math
from dataclasses import dataclass
from typing import Annotated

import numpy as np
import pandas as pd
import trellis
from fi_core.views import ViewSpec
from numpy.typing import NDArray
from pydantic import Field
from trellis import Output, Table

from trellis_examples.compliance import Check, told_apart
from trellis_examples.datasets import trades
from trellis_examples.datasets.munis import MUNI_UNIVERSE
from trellis_examples.meta import owned
from trellis_examples.models.muni_liquidity import views
from trellis_examples.models.muni_liquidity.analysis import build_analysis_datasets
from trellis_examples.models.muni_liquidity.tables import LOTS, PORTFOLIOS, RULES, LotLiquidation, LotSale, Metrics, RungImpact
from trellis_examples.quant.dates import days_since, years_until
from trellis_examples.quant.program import Program
from trellis_examples.quant.tax import FEDERAL_LT_RATE, LONG_TERM_DAYS, gains_tax, opening_gains
from trellis_examples.rows import only

__all__ = ["Data", "Meta", "Metrics", "Outputs", "Params", "Results", "build_analysis_datasets", "describe_views", "prepare_portfolio", "prepare_run", "solve"]

LOT = 5_000
UNIT = 1_000.0
"""The program works in thousands of dollars, so its numbers are of a size."""

type Floats = NDArray[np.float64]


class Params(trellis.Params):
    min_remaining_lot_usd: Annotated[int, Field(ge=5_000, le=250_000)] = 25_000
    """The least face a lot sold in part must keep. A smaller remnant, dust, trades at a poor price."""
    min_sale_usd: Annotated[int, Field(ge=5_000, le=250_000)] = 10_000
    """The smallest face worth selling."""
    max_overshoot_usd: Annotated[float, Field(ge=6_500, le=100_000)] = 7_500.0
    """The most that may be raised beyond the target. One $5,000 piece can cost over $6,000, so less cannot always be met."""
    cash_reserve_usd: Annotated[float, Field(ge=0, le=250_000)] = 5_000.0
    """Cash the account keeps for fees. Cash above it goes to the withdrawal before anything is sold."""
    rung_drift_penalty_bps: Annotated[float, Field(ge=0, le=500)] = 40.0
    """What moving a dollar away from an even sale of every rung costs, in basis points of it. Higher keeps the ladder's
    shape at the price of more tax."""
    max_rung_drift_pct: Annotated[float, Field(ge=0, le=1)] = 0.25
    """The drift of the ladder's shape past which the run warns."""
    carryforward_value: Annotated[float, Field(ge=0, le=1)] = 0.4
    """What a loss the year cannot use is worth, as a part of what it would save at the long-term rate. At nothing, gains
    are sold for free as long as losses cover them."""
    max_cost_pct: Annotated[float, Field(ge=0, le=0.5)] = 0.06
    """The most the tax and trading cost may be, as a part of the cash raised. A dearer withdrawal is rejected for a
    person to look at."""


class Data(trellis.Datasets):
    portfolios = PORTFOLIOS
    withdrawal_lots = LOTS
    muni_universe = MUNI_UNIVERSE


class Results(trellis.Results):
    proposals = Table(LotSale, key=("proposal_id",))
    lot_liquidation = Table(LotLiquidation, key=("lot_id",))
    rung_impact = Table(RungImpact, key=("rung",))
    compliance = Table(Check, key=("rule_id",))


class Outputs(trellis.Outputs):
    orders = Output(trades.orders, to="order_staging")


Meta = owned("Raises a client's withdrawal from its muni lots at the least tax, trading cost and harm to the ladder")


@dataclass(frozen=True)
class Client:
    withdrawal: float
    cash: float
    short_rate: float
    long_rate: float
    short: float
    long: float
    """The year's gains so far, after the losses carried in."""


@dataclass(frozen=True)
class Account:
    portfolio_id: str
    client: Client
    lot_ids: list[str]
    bond_ids: list[str]
    pieces: NDArray[np.int64]
    """Each lot's face, in $5,000 pieces."""
    bid: Floats
    full_bid: Floats
    """The bid with accrued interest."""
    half_spread: Floats
    price: Floats
    basis: Floats
    duration: Floats
    held_days: NDArray[np.int64]
    rung: NDArray[np.int64]

    @property
    def money(self) -> Floats:
        """The cash a piece of each lot raises."""
        return self.full_bid * LOT / 100.0

    @property
    def gain(self) -> Floats:
        """What selling a piece of each lot realizes."""
        return (self.bid - self.basis) * LOT / 100.0

    @property
    def is_short(self) -> NDArray[np.bool_]:
        return self.held_days <= LONG_TERM_DAYS


def prepare_run(data: Data, params: Params) -> pd.DataFrame:
    bonds = data.muni_universe[["bond_id", "price", "accrued", "bid_ask_pts", "effective_duration", "maturity_date"]]
    return bonds.assign(rung=np.floor(years_until(bonds["maturity_date"], data.as_of_date) + 0.5).astype(np.int64)).set_index("bond_id")


def prepare_portfolio(data: Data, inputs: pd.DataFrame, params: Params) -> Account:
    row = only(data.portfolios)
    lots = data.withdrawal_lots.sort_values("lot_id", ignore_index=True)
    if unknown := sorted(set(lots["bond_id"]) - set(inputs.index)):
        msg = f"it holds {unknown}, which the universe does not price"
        raise trellis.Reject(msg)
    bonds = inputs.loc[lots["bond_id"]]
    short, long = opening_gains(row.number("short_gains_ytd_usd"), row.number("long_gains_ytd_usd"), row.number("loss_carryforward_usd"))
    surtax = row.number("niit_rate") + row.number("state_rate")
    price, half = bonds["price"].to_numpy(dtype=np.float64), bonds["bid_ask_pts"].to_numpy(dtype=np.float64)
    return Account(
        portfolio_id=str(data.portfolio_id),
        client=Client(
            withdrawal=row.number("withdrawal_usd"),
            cash=row.number("cash_usd"),
            short_rate=row.number("federal_rate") + surtax,
            long_rate=FEDERAL_LT_RATE + surtax,
            short=short,
            long=long,
        ),
        lot_ids=lots["lot_id"].astype(str).tolist(),
        bond_ids=lots["bond_id"].astype(str).tolist(),
        pieces=(lots["face_usd"].to_numpy(dtype=np.float64) // LOT).astype(np.int64),
        bid=price - half,
        full_bid=price - half + bonds["accrued"].to_numpy(dtype=np.float64),
        half_spread=half,
        price=price,
        basis=lots["basis_price"].to_numpy(dtype=np.float64),
        duration=bonds["effective_duration"].to_numpy(dtype=np.float64),
        held_days=days_since(lots["acquired_date"], data.as_of_date),
        rung=bonds["rung"].to_numpy(dtype=np.int64),
    )


def solve(portfolio: Account, inputs: pd.DataFrame, params: Params) -> Results:
    client = portfolio.client
    needed = client.withdrawal - max(client.cash - params.cash_reserve_usd, 0.0)
    available = float(portfolio.pieces @ portfolio.money)
    if needed <= 0:
        return Results(reasons=[f"the account's cash of ${client.cash:,.0f} already covers the ${client.withdrawal:,.0f} withdrawal, so there is nothing to sell"])
    if needed > available:
        return Results(reasons=[f"the withdrawal needs ${needed:,.0f}, and selling every lot raises ${available:,.0f}"])
    sold = _choose(portfolio, params, needed)
    if sold is None:
        return Results(
            reasons=[
                f"no set of whole lots raises ${needed:,.0f} to ${needed + params.max_overshoot_usd:,.0f} while keeping ${params.min_remaining_lot_usd:,} in each lot sold in part"
            ]
        )
    return _decision(portfolio, params, sold, needed)


def _choose(account: Account, params: Params, needed: float) -> NDArray[np.int64] | None:
    """How many pieces of each lot to sell."""
    client, count = account.client, len(account.pieces)
    money, gain, short = account.money / UNIT, account.gain / UNIT, account.is_short
    keep, least = math.ceil(params.min_remaining_lot_usd / LOT), math.ceil(params.min_sale_usd / LOT)
    program = Program()
    cost = account.half_spread * LOT / 100.0 / UNIT
    whole = program.switches(count, cost=cost * account.pieces)
    part = program.lots(count, cost=cost, least=least, most=(account.pieces - keep).astype(np.float64))
    split = program.switches(count)
    for lot in range(count):
        # sold whole, or in part, and not both
        program.at_most([(part[lot : lot + 1], 1.0), (split[lot : lot + 1], -float(account.pieces[lot]))], 0.0)
        program.at_most([(whole[lot : lot + 1], 1.0), (split[lot : lot + 1], 1.0)], 1.0)
    program.between([(whole, money * account.pieces), (part, money)], needed / UNIT, (needed + params.max_overshoot_usd) / UNIT)

    # The year's net gain in each term, then the tax on the two, or what a net loss is worth later. It is convex where the
    # long-term net is a gain and where it is a loss, but not across the two, so one switch says which. Each limit is
    # relaxed, on the side where it does not hold, by no more than the two sides' taxes can differ there, which keeps the
    # relaxation close.
    each = gain * account.pieces
    openings = (client.short / UNIT, client.long / UNIT)
    least_net = np.array([opening + np.minimum(each[mask], 0.0).sum() for mask, opening in zip((short, ~short), openings, strict=True)])
    most_net = np.array([opening + np.maximum(each[mask], 0.0).sum() for mask, opening in zip((short, ~short), openings, strict=True)])
    nets = program.amounts(2, low=least_net, high=most_net)
    for place, (mask, opening) in enumerate(((short, openings[0]), (~short, openings[1]))):
        program.equal([(nets[place : place + 1], -1.0), (whole, each * mask), (part, gain * mask)], -opening)
    tax, long_loss = program.amounts(1, cost=1.0, low=-np.inf), program.switches(1)
    net_short, net_long = nets[:1], nets[1:]
    high, low = client.short_rate, client.long_rate
    most_loss, most_gain = max(-float(least_net[1]), 0.0), max(float(most_net[1]), 0.0)
    program.at_least([(net_long, 1.0), (long_loss, most_loss)], 0.0)
    program.at_most([(net_long, 1.0), (long_loss, most_gain)], most_gain)
    program.at_least([(tax, 1.0), (net_short, -high), (net_long, -low), (long_loss, (high - low) * most_loss)], 0.0)
    program.at_least([(tax, 1.0), (net_short, -low), (net_long, -low)], 0.0)
    later = params.carryforward_value * low
    program.at_least([(tax, 1.0), (net_short, -later), (net_long, -later)], 0.0)
    program.at_least([(tax, 1.0), (net_short, -high), (net_long, -high), (long_loss, -(high - low) * most_gain)], -(high - low) * most_gain)

    # a rung that gives up more, or less, than its even share of the sale bends the ladder
    before = account.pieces * money
    for rung in np.unique(account.rung):
        here = account.rung == rung
        share = float(before[here].sum() / before.sum())
        program.near([(whole, before * (here - share)), (part, money * (here - share))], 0.0, params.rung_drift_penalty_bps / 1e4)
    solution = program.solve(gap=1e-3, nodes=100)
    if solution is None:
        return None
    return (solution[whole] * account.pieces + solution[part]).astype(np.int64)


def _tax(client: Client, short: float, long: float) -> float:
    """The tax the sales add to the year's."""
    rates = {"short_rate": client.short_rate, "long_rate": client.long_rate}
    return gains_tax(client.short + short, client.long + long, **rates) - gains_tax(client.short, client.long, **rates)


def _decision(account: Account, params: Params, sold: NDArray[np.int64], needed: float) -> Results:
    client, short, face = account.client, account.is_short, sold * float(LOT)
    money, gain = sold * account.money, sold * account.gain
    raised, trading = float(money.sum()), float(face @ account.half_spread) / 100.0
    tax = _tax(client, float(gain[short].sum()), float(gain[~short].sum()))
    even = raised / float(account.pieces @ account.money)
    all_gain = account.pieces * account.gain
    pro_rata = _tax(client, even * float(all_gain[short].sum()), even * float(all_gain[~short].sum()))
    value, left = account.pieces * LOT * account.price / 100.0, (account.pieces - sold) * LOT * account.price / 100.0
    rungs = np.unique(account.rung)
    before = np.array([value[account.rung == rung].sum() for rung in rungs])
    after = np.array([left[account.rung == rung].sum() for rung in rungs])
    remaining = float(left.sum())
    drift = 0.5 * float(np.abs(before / before.sum() - after / remaining).sum()) if remaining > 0 else 0.0
    share = (tax + trading) / raised
    picked = np.flatnonzero(sold)
    parts = (sold > 0) & (sold < account.pieces)
    smallest_left = float((account.pieces - sold)[parts].min() * LOT) if parts.any() else float(params.min_remaining_lot_usd)
    checks = [
        RULES.check("cash_raised", raised + client.withdrawal - needed, client.withdrawal),
        RULES.check("overshoot", raised - needed, params.max_overshoot_usd),
        RULES.check("no_dust", smallest_left, float(params.min_remaining_lot_usd)),
        RULES.check("min_sale", float(face[picked].min()), min(float(params.min_sale_usd), float(account.pieces[picked].min() * LOT))),
        RULES.check("cost", share, params.max_cost_pct),
        RULES.check("rung_drift", drift, params.max_rung_drift_pct),
    ]
    metrics = Metrics(
        withdrawal_usd=client.withdrawal,
        needed_usd=needed,
        raised_usd=raised,
        overshoot_usd=raised - needed,
        tax_usd=tax,
        trading_cost_usd=trading,
        total_cost_bps=share,
        short_gain_usd=float(gain[short].sum()),
        long_gain_usd=float(gain[~short].sum()),
        pro_rata_tax_usd=pro_rata,
        tax_avoided_usd=pro_rata - tax,
        rung_drift_pct=drift,
        duration_change=float(left @ account.duration / remaining - value @ account.duration / value.sum()) if remaining > 0 else 0.0,
        lots_sold=float(len(picked)),
    )
    costs, most = told_apart(share, params.max_cost_pct, "%", decimals=1)
    reasons = [f"the withdrawal costs {costs} in tax and trading, over the {most} allowed without a review"] if "cost" in RULES.failed(checks) else []
    rung_impact = pd.DataFrame({"rung": rungs, "before_usd": before, "sold_usd": before - after, "after_usd": after})
    return Results(
        proposals=_proposals(account, sold), lot_liquidation=_lots(account, sold), rung_impact=rung_impact, compliance=RULES.table(checks), metrics=metrics, reasons=reasons
    )


def _terms(account: Account) -> NDArray[np.str_]:
    return np.where(account.is_short, "Short", "Long")


def _proposals(account: Account, sold: NDArray[np.int64]) -> pd.DataFrame:
    picked = np.flatnonzero(sold)
    face = sold[picked] * float(LOT)
    return pd.DataFrame(
        {
            "proposal_id": [f"{account.lot_ids[lot]}:S" for lot in picked],
            "side": "Sell",
            "bond_id": [account.bond_ids[lot] for lot in picked],
            "face_usd": face,
            "limit_price": account.bid[picked],
            "net_money_usd": sold[picked] * account.money[picked],
            "cost_usd": face * account.half_spread[picked] / 100.0,
            "lot_id": [account.lot_ids[lot] for lot in picked],
            "term": _terms(account)[picked],
            "realized_gain_usd": sold[picked] * account.gain[picked],
        }
    )


def _lots(account: Account, sold: NDArray[np.int64]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "lot_id": account.lot_ids,
            "bond_id": account.bond_ids,
            "term": _terms(account),
            "held_days": account.held_days,
            "face_before_usd": account.pieces * float(LOT),
            "face_sold_usd": sold * float(LOT),
            "face_left_usd": (account.pieces - sold) * float(LOT),
            "gain_usd": account.pieces * account.gain,
            "gain_pct": account.bid / account.basis - 1.0,
            "outcome": np.select([sold == account.pieces, sold > 0], ["Sold in full", "Sold in part"], "Kept"),
        }
    )


def describe_views() -> ViewSpec:
    """The model's workspace, as data."""
    return views.view_spec(Params)
