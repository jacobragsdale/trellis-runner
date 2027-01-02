"""Sells what a taxable account must leave: bonds of restricted issuers, fallen angels, names on the watchlist, and
whatever puts an issuer over its cap.

Selling fast moves the price; selling slowly holds the risk. For each bond and day an integer program chooses the piece to
sell. It pays half the bid-ask spread, an impact that grows with the square root of the day's share of volume, and a
charge for each day a dollar is still held, which is highest for restricted issuers. Every exit has a deadline, and caps
on volume, on the day's sales, and on the day's fall in credit risk spread the shock."""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated

import numpy as np
import pandas as pd
import trellis
from fi_core.views import ViewSpec
from numpy.typing import NDArray
from pydantic import Field
from trellis import Output, Table

from trellis_examples.compliance import Check
from trellis_examples.datasets import trades
from trellis_examples.datasets.taxables import TAXABLE_UNIVERSE
from trellis_examples.meta import owned
from trellis_examples.models.taxable_liquidation import views
from trellis_examples.models.taxable_liquidation.analysis import build_analysis_datasets
from trellis_examples.models.taxable_liquidation.tables import HOLDINGS, PORTFOLIOS, RULES, URGENCIES, ExitSlice, ExitTrade, Metrics, ShockDay
from trellis_examples.quant.program import Block, Program
from trellis_examples.rows import only
from trellis_examples.taxable import MILLION, Bonds, Floats

__all__ = ["Data", "Meta", "Metrics", "Outputs", "Params", "Results", "build_analysis_datasets", "describe_views", "prepare_portfolio", "prepare_run", "solve"]

LOT = 5_000.0
HOLDING_WEIGHT = {"Restricted": 4.0, "Fallen angel": 2.0, "Watchlist": 1.0, "Over issuer cap": 0.5}
"""How much a day's delay costs each kind of exit, as a multiple of `urgency_bps`."""
LATE = 0.5
"""What a dollar unsold at its deadline costs the program: more than any sale does, so an exit is late only where the
caps leave no way to finish it."""
TANGENTS = (0.05, 0.2, 0.45, 0.75, 1.0)
"""Where the straight lines that stand in for the impact curve touch it, as shares of a day's most."""
MOST_SALES = 100
"""How many sales, each an exit on a day, are searched in full."""


class Params(trellis.Params):
    restricted_days: Annotated[int, Field(ge=1, le=20)] = 3
    """The trading days allowed to leave a restricted issuer."""
    fallen_angel_days: Annotated[int, Field(ge=1, le=20)] = 6
    """The trading days allowed to leave an issuer that has fallen to high yield."""
    watchlist_days: Annotated[int, Field(ge=1, le=20)] = 10
    """The trading days allowed to leave a watchlist issuer, or to bring an issuer under its cap."""
    sell_watchlist: bool = True
    """Whether to leave watchlist issuers at all, or only those restricted, fallen, or over the cap."""
    max_issuer_pct: Annotated[float, Field(gt=0, le=0.5)] = 0.05
    """The most of the account in one corporate issuer. Only the excess is sold."""
    max_adv_pct: Annotated[float, Field(gt=0, le=1)] = 0.20
    """The most of a bond's average daily volume to sell in a day."""
    max_daily_pct: Annotated[float, Field(gt=0, le=1)] = 0.05
    """The most of the account to sell in a day."""
    max_dts_drop_pct: Annotated[float, Field(gt=0, le=1)] = 0.15
    """The most of the account's credit risk, duration times spread, to shed in a day."""
    urgency_bps: Annotated[float, Field(ge=0, le=100)] = 6.0
    """What a day's delay costs, in basis points of a watchlist bond's value. It counts double for a fallen angel, and four
    times for a restricted issuer. Higher sells sooner and pays more impact."""
    impact_bps: Annotated[float, Field(ge=0, le=500)] = 120.0
    """What selling a whole day's volume at once is expected to cost, in basis points, for a bond with a duration times
    spread of 1,000. Impact scales with that risk, and with the square root of the share of volume."""
    max_cost_pct: Annotated[float, Field(gt=0, le=0.2)] = 0.03
    """The most the exits may cost, as a share of what is sold."""
    min_piece_usd: Annotated[int, Field(ge=5_000, le=1_000_000)] = 50_000
    """The smallest piece to sell in a day, and the smallest position to leave, in face."""


class Data(trellis.Datasets):
    portfolios = PORTFOLIOS
    exit_holdings = HOLDINGS
    taxable_universe = TAXABLE_UNIVERSE


class Results(trellis.Results):
    proposals = Table(ExitTrade, key=("proposal_id",))
    exit_schedule = Table(ExitSlice, key=("bond_id", "day"))
    risk_shock = Table(ShockDay, key=("day",))
    compliance = Table(Check, key=("rule_id",))


class Outputs(trellis.Outputs):
    orders = Output(trades.orders, to="order_staging")


Meta = owned("Sells restricted issuers, fallen angels, watchlist names and issuer excess on a schedule that weighs impact against delay")


@dataclass(frozen=True)
class Account:
    portfolio_id: str
    cash: float
    face: Floats


@dataclass(frozen=True)
class Exits:
    """The bonds an account sells from. Every array has one entry each."""

    place: NDArray[np.int64]
    """Its place in the universe."""
    urgency: list[str]
    lots: NDArray[np.int64]
    """The lots held."""
    whole: NDArray[np.bool_]
    """Whether all of it goes, or only enough to bring its issuer under the cap."""
    deadline: NDArray[np.int64]
    excess: dict[str, float]
    """For each issuer over the cap, the market value to sell, in millions."""


def prepare_run(data: Data, params: Params) -> Bonds:
    return Bonds.of(data.taxable_universe)


def prepare_portfolio(data: Data, inputs: Bonds, params: Params) -> Account:
    row = only(data.portfolios)
    if data.exit_holdings.empty:
        msg = "it holds nothing"
        raise trellis.Reject(msg)
    return Account(portfolio_id=str(data.portfolio_id), cash=row.number("cash_usd"), face=inputs.held(data.exit_holdings))


def solve(portfolio: Account, inputs: Bonds, params: Params) -> Results:
    exits = _exits(portfolio, inputs, params)
    if not len(exits.place):
        return Results(reasons=["it holds nothing it must leave: no restricted, fallen or watchlist issuer, and none over the cap"])
    schedule = _schedule(portfolio, inputs, exits, params)
    if schedule is None or not schedule.any():
        return Results(reasons=[f"no schedule sells its exits in pieces of ${params.min_piece_usd:,} within the caps"])
    return _decision(portfolio, inputs, exits, schedule, params)


def _exits(account: Account, bonds: Bonds, params: Params) -> Exits:
    total = account.cash + float(account.face @ bonds.full_price)
    held = account.face > 0
    leave = {"Restricted": params.restricted_days, "Fallen angel": params.fallen_angel_days}
    if params.sell_watchlist:
        leave["Watchlist"] = params.watchlist_days
    goes = held & np.isin(bonds.status, list(leave))
    found: list[tuple[int, str, bool, int]] = [(int(place), str(bonds.status[place]), True, leave[str(bonds.status[place])]) for place in np.flatnonzero(goes)]
    excess: dict[str, float] = {}
    worth = account.face * bonds.full_price
    piece = params.min_piece_usd
    stays = held & ~goes & ~bonds.is_government
    for issuer in np.unique(bonds.issuer[stays]):
        places = np.flatnonzero(stays & (bonds.issuer == issuer))
        over = float(worth[places].sum()) - params.max_issuer_pct * total
        if over <= 0:
            continue
        # where the excess would leave less than a piece, all of it goes
        all_goes = over > float(((account.face[places] - piece) * bonds.full_price[places]).clip(min=0).sum())
        if not all_goes:
            excess[str(issuer)] = over / MILLION
        found += [(int(place), "Over issuer cap", all_goes, params.watchlist_days) for place in places]
    found.sort(key=lambda exit_: (URGENCIES.index(exit_[1]), exit_[0]))
    place = np.array([exit_[0] for exit_ in found], dtype=np.int64)
    return Exits(
        place=place,
        urgency=[exit_[1] for exit_ in found],
        lots=np.round(account.face[place] / LOT).astype(np.int64),
        whole=np.array([exit_[2] for exit_ in found], dtype=bool),
        deadline=np.array([exit_[3] for exit_ in found], dtype=np.int64),
        excess=excess,
    )


def _schedule(account: Account, bonds: Bonds, exits: Exits, params: Params) -> NDArray[np.int64] | None:
    """The lots to sell of each exit on each day: a row per exit, and a column per day."""
    place, days = exits.place, int(exits.deadline.max())
    value = bonds.full_price[place] * LOT / MILLION
    total = (account.cash + float(account.face @ bonds.full_price)) / MILLION
    credit_risk = float(account.face @ (bonds.full_price * bonds.dts)) / MILLION
    piece = np.minimum(math.ceil(params.min_piece_usd / LOT), exits.lots)
    most = np.minimum(exits.lots, np.floor(params.max_adv_pct * bonds.adv[place] / LOT))
    most = np.minimum(most, np.floor(params.max_daily_pct * total / value))
    program = Program()
    sold: list[tuple[int, Block]] = []
    for exit_, urgency in enumerate(exits.urgency):
        until = int(exits.deadline[exit_])
        delay = value[exit_] * params.urgency_bps / 1e4 * HOLDING_WEIGHT[urgency] * np.arange(until)
        lots = program.lots(until, cost=delay + value[exit_] * bonds.half_spread[place[exit_]], least=float(piece[exit_]), most=float(most[exit_]))
        sold.append((exit_, lots))
        _charge_impact(program, lots, value[exit_], float(most[exit_]) * value[exit_], _impact_rate(bonds, place[exit_], params))
        if exits.whole[exit_]:
            unsold = program.amounts(1, cost=value[exit_] * LATE)
            program.equal([(lots, 1.0), (unsold, 1.0)], float(exits.lots[exit_]))
        else:
            program.at_most([(lots, 1.0)], float(exits.lots[exit_] - piece[exit_]))
    for issuer, over in exits.excess.items():
        short = program.amounts(1, cost=LATE)
        program.at_least([*((lots, value[exit_]) for exit_, lots in sold if not exits.whole[exit_] and bonds.issuer[place[exit_]] == issuer), (short, 1.0)], over)
    for day in range(days):
        today = [(lots[day : day + 1], value[exit_]) for exit_, lots in sold if day < len(lots)]
        program.at_most(today, params.max_daily_pct * total)
        shed = [(lots[day : day + 1], value[exit_] * bonds.dts[place[exit_]] / 100.0) for exit_, lots in sold if day < len(lots)]
        program.at_most(shed, params.max_dts_drop_pct * credit_risk / 100.0)
    # A cap that makes most of an account an exit leaves too many sales to search in full.
    sales = int(exits.deadline.sum())
    solution = program.solve(gap=1e-2, nodes=100 if sales <= MOST_SALES else 15)
    if solution is None:
        return None
    schedule = np.zeros((len(place), days), dtype=np.int64)
    for exit_, lots in sold:
        schedule[exit_, : len(lots)] = np.round(solution[lots])
    return schedule


def _impact_rate(bonds: Bonds, place: int, params: Params) -> float:
    """The impact of selling a million dollars of a bond in a day, as a fraction of it. It grows with the square root."""
    volume = bonds.adv[place] * bonds.full_price[place] / MILLION
    return params.impact_bps / 1e4 * float(bonds.dts[place]) / 1_000.0 / math.sqrt(max(volume, 1e-9))


def _charge_impact(program: Program, lots: Block, value: float, most: float, rate: float) -> None:
    """Charges each day's `rate * v ** 1.5`, by straight lines under the curve: it is convex, so they hold from below."""
    if rate <= 0 or most <= 0:
        return
    cost = program.amounts(len(lots), cost=1.0)
    for share in TANGENTS:
        touch = share * most
        slope, start = 1.5 * rate * math.sqrt(touch), 0.5 * rate * touch**1.5
        for day in range(len(lots)):
            program.at_least([(cost[day : day + 1], 1.0), (lots[day : day + 1], -slope * value)], -start)


def _decision(account: Account, bonds: Bonds, exits: Exits, schedule: NDArray[np.int64], params: Params) -> Results:
    total = account.cash + float(account.face @ bonds.full_price)
    place = exits.place
    face = schedule.astype(np.float64) * LOT
    worth = face * bonds.full_price[place][:, None]
    rates = np.array([_impact_rate(bonds, at, params) for at in place])[:, None]
    impact = rates * (worth / MILLION) ** 1.5 * MILLION
    spread = face * (bonds.price[place] * bonds.half_spread[place])[:, None] / 100.0
    share = face / bonds.adv[place][:, None]
    shocks = _shocks(account, bonds, exits, worth, total)
    drop = -np.diff(shocks["dts"].to_numpy()) / max(float(shocks["dts"].iloc[0]), 1e-9)
    cost_pct = float((impact + spread).sum() / worth.sum())
    left = account.face.copy()
    left[place] -= face.sum(axis=1)
    checks = _checks(
        account,
        bonds,
        exits,
        params,
        face=face,
        left=left,
        total=total,
        participation=float(share.max()),
        day_share=float(worth.sum(axis=0).max() / total),
        drop=float(drop.max()),
        cost=cost_pct,
    )
    sells = np.flatnonzero(schedule.any(axis=1))
    rows, days = np.nonzero(schedule)
    metrics = Metrics(
        account_usd=total,
        exit_usd=float(worth.sum()),
        proceeds_usd=float((worth - impact - spread).sum()),
        spread_cost_usd=float(spread.sum()),
        impact_usd=float(impact.sum()),
        cost_pct=cost_pct,
        average_day=float((worth * np.arange(1, schedule.shape[1] + 1)).sum() / worth.sum()),
        last_day=float(days.max() + 1),
        first_day_usd=float(worth[:, 0].sum()),
        dts_before=float(shocks["dts"].iloc[0]),
        dts_after=float(shocks["dts"].iloc[-1]),
        spread_duration_before=float(shocks["spread_duration"].iloc[0]),
        spread_duration_after=float(shocks["spread_duration"].iloc[-1]),
        worst_dts_drop=float(drop.max()),
        peak_participation=float(share.max()),
        exits=float(len(sells)),
    )
    slices = pd.DataFrame(
        {
            "bond_id": bonds.ids[place[rows]],
            "day": days + 1,
            "urgency": [exits.urgency[row] for row in rows],
            "face_usd": face[rows, days],
            "proceeds_usd": (worth - impact - spread)[rows, days],
            "spread_cost_usd": spread[rows, days],
            "impact_usd": impact[rows, days],
            "participation": share[rows, days],
        }
    )
    return Results(
        proposals=_parents(account, bonds, exits, schedule=schedule, sells=sells, impact=impact, spread=spread),
        exit_schedule=slices,
        risk_shock=shocks,
        compliance=RULES.table(checks),
        metrics=metrics,
        reasons=RULES.reasons(checks),
    )


def _shocks(account: Account, bonds: Bonds, exits: Exits, worth: Floats, total: float) -> pd.DataFrame:
    """The account's risk after each day, with what is sold held as cash."""
    place, sold = exits.place, worth.sum(axis=0)
    gone = np.concatenate([np.zeros((len(place), 1)), worth.cumsum(axis=1)], axis=1)
    held = account.face * bonds.full_price

    def after(risk: Floats) -> Floats:
        return (float(held @ risk) - risk[place] @ gone) / total

    return pd.DataFrame(
        {
            "day": np.arange(len(sold) + 1),
            "sold_usd": np.concatenate([[0.0], sold]),
            "left_usd": np.maximum(sold.sum() - np.concatenate([[0.0], sold.cumsum()]), 0.0),
            "dts": after(bonds.dts),
            "spread_duration": after(bonds.spread_duration),
            "duration": after(bonds.duration),
            "cash_weight": (account.cash + gone.sum(axis=0)) / total,
        }
    )


def _parents(account: Account, bonds: Bonds, exits: Exits, *, schedule: NDArray[np.int64], sells: NDArray[np.int64], impact: Floats, spread: Floats) -> pd.DataFrame:
    place = exits.place[sells]
    face = schedule[sells].sum(axis=1) * LOT
    return pd.DataFrame(
        {
            "proposal_id": [f"{account.portfolio_id}:{bond}:S" for bond in bonds.ids[place]],
            "side": "Sell",
            "bond_id": bonds.ids[place],
            "face_usd": face,
            "limit_price": bonds.bid[place],
            "net_money_usd": face * (bonds.bid[place] + bonds.accrued[place]) / 100.0,
            "cost_usd": spread[sells].sum(axis=1),
            "urgency": [exits.urgency[exit_] for exit_ in sells],
            "held_usd": account.face[place],
            "first_day_usd": schedule[sells, 0] * LOT,
            "days": (schedule[sells] > 0).sum(axis=1),
            "last_day": [int(np.flatnonzero(row).max()) + 1 for row in schedule[sells]],
            "impact_usd": impact[sells].sum(axis=1),
        }
    )


def _checks(
    account: Account, bonds: Bonds, exits: Exits, params: Params, *, face: Floats, left: Floats, total: float, participation: float, day_share: float, drop: float, cost: float
) -> Sequence[tuple[str, str, float, float]]:
    unsold = np.where(exits.whole, left[exits.place] * bonds.full_price[exits.place], 0.0)
    restricted = np.array([urgency == "Restricted" for urgency in exits.urgency])
    company = ~bonds.is_government
    issuers = pd.Series(left[company] * bonds.full_price[company] / total).groupby(bonds.issuer[company]).sum()
    # selling all of a small position is the one small piece allowed
    sizes = [float(size) for line, held in enumerate(account.face[exits.place].tolist()) for size in face[line].tolist() if 0 < size < held]
    remains = [float(size) for size in left[exits.place] if size > 0]
    return [
        RULES.check("restricted_left", float(unsold[restricted].sum()), 0.0),
        RULES.check("late", float(unsold[~restricted].sum()), 0.0),
        RULES.check("issuer_cap", float(issuers.max()) if len(issuers) else 0.0, params.max_issuer_pct),
        RULES.check("participation", participation, params.max_adv_pct),
        RULES.check("daily_sales", day_share, params.max_daily_pct),
        RULES.check("dts_drop", drop, params.max_dts_drop_pct),
        RULES.check("cost", cost, params.max_cost_pct),
        RULES.check("min_piece", min([*sizes, *remains], default=float(params.min_piece_usd)), float(params.min_piece_usd)),
    ]


def describe_views() -> ViewSpec:
    """The model's workspace, as data."""
    return views.view_spec(Params)
