"""Builds each client a ladder of munis: an equal share of its cash in every rung, in the bonds that pay that client the
most after tax, within its caps on issuers, states, AMT bonds and discount bonds.

A run holds a thousand clients or more. What they share, the bonds each rung may use as numpy arrays, is prepared once,
and a client's own part is its tax rates, so one decision takes under a millisecond."""

import heapq
import math
from dataclasses import dataclass
from typing import Annotated, Literal

import numpy as np
import pandas as pd
import trellis
from fi_core.views import ViewSpec
from numpy.typing import NDArray
from pydantic import Field
from trellis import Output, Table

from trellis_examples.compliance import Check, told_apart
from trellis_examples.datasets import trades
from trellis_examples.datasets.munis import MUNI_UNIVERSE, STATES
from trellis_examples.meta import owned
from trellis_examples.models.muni_ladder import views
from trellis_examples.models.muni_ladder.analysis import build_analysis_datasets
from trellis_examples.models.muni_ladder.tables import PORTFOLIOS, RULES, LadderRung, LadderTrade, Metrics
from trellis_examples.quant.dates import years_until
from trellis_examples.quant.ratings import SCORE
from trellis_examples.rows import records

__all__ = ["Data", "Meta", "Metrics", "Outputs", "Params", "Results", "build_analysis_datasets", "describe_views", "prepare_portfolio", "prepare_run", "solve"]

LOT = 5_000
"""Munis trade in $5,000 pieces."""

type Floats = NDArray[np.float64]
type Ints = NDArray[np.int64]


class Params(trellis.Params):
    min_rating: Literal["AA", "AA-", "A", "A-"] = "A-"
    """The lowest rating a ladder may hold."""
    allow_amt: bool = True
    """Lets clients who do not pay the alternative minimum tax hold private-activity bonds. Those who pay it never do."""
    max_amt_pct: Annotated[float, Field(ge=0, le=1)] = 0.20
    """The most of an account in private-activity bonds."""
    de_minimis_buffer_pts: Annotated[float, Field(ge=0, le=5)] = 0.5
    """How far above its de minimis price a bond must trade, in points: closer, a small rise in yields would make its
    discount taxable as income and its price would drop."""
    max_issuer_pct: Annotated[float, Field(gt=0, le=1)] = 0.25
    """The most of an account in one obligor's bonds."""
    max_state_pct: Annotated[float, Field(gt=0, le=1)] = 0.45
    """The most of an account in one state's bonds, except the state a client's mandate is for."""
    min_lot_usd: Annotated[int, Field(ge=5_000, le=250_000)] = 25_000
    """The smallest purchase, in face. Smaller pieces trade at a worse price."""
    bonds_per_rung: Annotated[int, Field(ge=1, le=3)] = 1
    """How many bonds a rung is spread across when it is large enough. More are used where a cap leaves a rung short."""
    max_rung_drift_pct: Annotated[float, Field(ge=0.05, le=1)] = 0.40
    """How far a rung may be from an equal share of the account, as a part of that share."""
    min_invested_pct: Annotated[float, Field(ge=0, le=1)] = 0.90
    """The least of an account's cash that must be put to work."""
    min_tey_pct: Annotated[float, Field(ge=0, le=0.12)] = 0.03
    """The least tax-equivalent yield a ladder must average. A client whose ladder pays less is rejected."""
    liquidity_penalty_bps: Annotated[float, Field(ge=0, le=25)] = 1.5
    """The yield given up for each point of liquidity score, when two bonds compete for a rung."""


class Data(trellis.Datasets):
    portfolios = PORTFOLIOS
    muni_universe = MUNI_UNIVERSE


class Results(trellis.Results):
    proposals = Table(LadderTrade, key=("bond_id",))
    ladder_rungs = Table(LadderRung, key=("rung",))
    compliance = Table(Check, key=("rule_id",))


class Outputs(trellis.Outputs):
    orders = Output(trades.orders, to="order_staging")


Meta = owned("Builds a client's muni ladder: an equal share in each rung, in the bonds that pay that client the most after tax")


@dataclass(frozen=True)
class Client:
    portfolio_id: str
    home: int
    """The client's state, by its place in `STATES`."""
    mandate: int
    """The state its mandate is for, or -1 for a national ladder."""
    in_state_rate: float
    """The combined rate a taxable bond's income would bear beside a bond of the client's own state."""
    other_rate: float
    amt_sensitive: bool
    cash: float
    first: int
    last: int


@dataclass(frozen=True, slots=True)
class Bond:
    """What filling a ladder reads of a bond."""

    cost: float
    """What a lot costs in dollars, with accrued interest."""
    lots: int
    """Lots on offer."""
    issuer: int
    state: int
    amt: bool
    rung: int


@dataclass(frozen=True)
class RunInputs:
    """What every client shares: the bonds that pass the run's params, best rung by rung, and each client."""

    bond_ids: NDArray[np.object_]
    issuer: Ints
    state: Ints
    amt: NDArray[np.bool_]
    offer: Floats
    """The clean price a purchase pays: the mid price, and half the bid-ask spread."""
    cost: Floats
    """What a lot costs in dollars, with accrued interest."""
    half_spread: Floats
    ytw: Floats
    duration: Floats
    coupon: Floats
    cushion: Floats
    """Points of price above the de minimis line."""
    penalty: Floats
    rungs: dict[int, Ints]
    """Which bonds may fill each rung."""
    bonds: tuple[Bond, ...]
    """Each bond by its place in the arrays, for what is decided a bond at a time, where an array is slow to read."""
    issuers: int
    clients: dict[str, Client]


@dataclass(frozen=True)
class Ladder:
    client: Client


def prepare_run(data: Data, params: Params) -> RunInputs:
    bonds = data.muni_universe
    years = years_until(bonds["maturity_date"], data.as_of_date)
    cushion = (bonds["price"] - bonds["de_minimis_price"]).to_numpy(dtype=np.float64)
    allowed = (bonds["rating"].astype(str).map(SCORE) <= SCORE[params.min_rating]).to_numpy() & (cushion >= params.de_minimis_buffer_pts)
    bonds, years, cushion = bonds[allowed].reset_index(drop=True), years[allowed], cushion[allowed]
    rung = np.maximum(np.floor(years + 0.5), 1).astype(np.int64)
    offer = (bonds["price"] + bonds["bid_ask_pts"]).to_numpy(dtype=np.float64)
    issuer = pd.factorize(bonds["issuer_id"].astype(str))[0].astype(np.int64)
    state = bonds["state"].astype(str).map(STATES.index).to_numpy(dtype=np.int64)
    amt = bonds["amt"].to_numpy(dtype=bool)
    cost = (offer + bonds["accrued"].to_numpy(dtype=np.float64)) * LOT / 100.0
    lots = (bonds["available_usd"].to_numpy(dtype=np.float64) // LOT).astype(np.int64)
    return RunInputs(
        bond_ids=bonds["bond_id"].to_numpy(dtype=object),
        issuer=issuer,
        state=state,
        amt=amt,
        offer=offer,
        cost=cost,
        half_spread=bonds["bid_ask_pts"].to_numpy(dtype=np.float64),
        ytw=bonds["ytw"].to_numpy(dtype=np.float64),
        duration=bonds["effective_duration"].to_numpy(dtype=np.float64),
        coupon=bonds["coupon"].to_numpy(dtype=np.float64),
        cushion=cushion,
        penalty=(10.0 - bonds["liquidity_score"].to_numpy(dtype=np.float64)) * params.liquidity_penalty_bps / 1e4,
        rungs={int(year): np.flatnonzero(rung == year) for year in np.unique(rung)},
        bonds=tuple(Bond(*values) for values in zip(*(found.tolist() for found in (cost, lots, issuer, state, amt, rung)), strict=True)),
        issuers=int(issuer.max(initial=0)) + 1,
        clients={client.portfolio_id: client for client in _clients(data.portfolios)},
    )


def _clients(listing: pd.DataFrame) -> list[Client]:
    return [
        Client(
            portfolio_id=row.text("portfolio_id"),
            home=STATES.index(row.text("home_state")),
            mandate=-1 if row.text("mandate") == "National" else STATES.index(row.text("mandate")),
            in_state_rate=row.number("federal_rate") + row.number("niit_rate") + row.number("state_rate"),
            other_rate=row.number("federal_rate") + row.number("niit_rate"),
            amt_sensitive=row.flag("amt_sensitive"),
            cash=row.number("cash_usd"),
            first=row.whole("first_rung"),
            last=row.whole("last_rung"),
        )
        for row in records(listing)
    ]


def prepare_portfolio(data: Data, inputs: RunInputs, params: Params) -> Ladder:
    return Ladder(client=inputs.clients[str(data.portfolio_id)])


def solve(portfolio: Ladder, inputs: RunInputs, params: Params) -> Results:
    client = portfolio.client
    if client.last < client.first:
        return Results(reasons=[f"its last rung, {client.last}, comes before its first, {client.first}"])
    in_state = inputs.state == client.home
    tey = inputs.ytw / (1.0 - np.where(in_state, client.in_state_rate, client.other_rate))
    filled = _fill(client, inputs, params, tey)
    if isinstance(filled, str):
        return Results(reasons=[filled])
    return _decision(client, inputs, params, filled, tey=tey, in_state=in_state)


@dataclass(slots=True)
class _Built:
    """A ladder as it is filled: the lots of each bond, what each rung has spent, and the dollars left under each cap."""

    held: list[int]
    spent: dict[int, float]
    cash: float
    issuer: list[float]
    state: list[float]
    amt: float


def _fill(client: Client, inputs: RunInputs, params: Params, tey: Floats) -> Ints | str:
    """How many lots of each bond the ladder holds, or why it cannot be built. The rungs with the fewest bonds to choose
    from choose first, so a cap is not spent where there were alternatives. If a rung still finds the caps spent, the
    ladder is built again with that rung first."""
    choices: dict[int, list[int]] = {year: [] for year in range(client.first, client.last + 1)}
    no_amt = client.amt_sensitive or not params.allow_amt
    for place in np.argsort(-(tey - inputs.penalty), kind="stable").tolist():  # best first
        bond = inputs.bonds[place]
        if bond.rung in choices and not (no_amt and bond.amt):
            choices[bond.rung].append(place)
    order = sorted(choices, key=lambda year: (len(choices[year]), year))
    least = client.cash / len(order) * (1.0 - params.max_rung_drift_pct)
    tried: set[int] = set()
    while True:
        built = _build(client, inputs, params, choices, order)
        failed = next((year for year in order if built.spent[year] < least), None)
        if failed is None:
            _top_up(choices, built, inputs, most=client.cash / len(order) * (1.0 + params.max_rung_drift_pct))
            # a drift of the whole share lets a rung stay empty, but not every rung
            return np.array(built.held, dtype=np.int64) if any(built.held) else _unfilled(client, params, order[0], 0.0, choices[order[0]])
        # a rung that goes first has every cap to itself, so one that fails there, or a second time, cannot be filled
        if failed in tried or failed == order[0]:
            return _unfilled(client, params, failed, built.spent[failed], choices[failed])
        tried.add(failed)
        order = [failed, *(year for year in order if year != failed)]


def _build(client: Client, inputs: RunInputs, params: Params, choices: dict[int, list[int]], order: list[int]) -> _Built:
    """A ladder whose rungs are filled in `order`, each with an equal share of the cash."""
    state_cap = [params.max_state_pct * client.cash] * len(STATES)
    if client.mandate >= 0:
        state_cap[client.mandate] = client.cash
    issuer_cap = [params.max_issuer_pct * client.cash] * inputs.issuers
    built = _Built(held=[0] * len(inputs.bonds), spent={}, cash=client.cash, issuer=issuer_cap, state=state_cap, amt=params.max_amt_pct * client.cash)
    least = math.ceil(params.min_lot_usd / LOT)
    for year in order:
        built.spent[year] = _fill_rung(choices[year], built, inputs, share=client.cash / len(order), least=least, spread=params.bonds_per_rung)
    return built


def _unfilled(client: Client, params: Params, year: int, spent: float, choices: list[int]) -> str:
    why = (
        f"whole lots of at least ${params.min_lot_usd:,} within the issuer and state caps reach ${spent:,.0f}"
        if choices
        else "no bond passes the rating, AMT and de minimis limits"
    )
    return f"the {year}-year rung needs ${client.cash / (client.last - client.first + 1):,.0f}: {why}"


def _fill_rung(ranked: list[int], built: _Built, inputs: RunInputs, *, share: float, least: int, spread: int) -> float:
    """Buys a rung's share in its best bonds: evenly across `spread` of them where each piece is a whole lot or more, and
    in as many more as the caps make it need."""
    spent = 0.0
    for place, chosen in enumerate(ranked):
        bond = inputs.bonds[chosen]
        left, cost = share - spent, bond.cost
        if left < least * cost:
            break
        pieces = max(min(spread - place, int(left // (least * cost))), 1)
        lots = min(_most(bond, built), int(left / pieces // cost))
        # a cap that leaves the next bond less than its smallest lot would leave it nothing, so this one gives some up
        over = left - lots * cost
        if cost <= over:
            smallest = least * max((inputs.bonds[other].cost for other in ranked[place + 1 :]), default=0.0)
            if over < smallest and left - smallest >= least * cost:
                lots = int((left - smallest) // cost)
        if lots < least:
            continue
        _take(chosen, lots, built, inputs)
        spent += lots * cost
    return spent


def _most(bond: Bond, built: _Built) -> int:
    dollars = min(built.cash, built.issuer[bond.issuer], built.state[bond.state])
    if bond.amt:
        dollars = min(dollars, built.amt)
    return min(int(dollars // bond.cost), bond.lots)


def _take(chosen: int, lots: int, built: _Built, inputs: RunInputs) -> None:
    bond = inputs.bonds[chosen]
    cost = lots * bond.cost
    built.held[chosen] += lots
    built.cash -= cost
    built.issuer[bond.issuer] -= cost
    built.state[bond.state] -= cost
    if bond.amt:
        built.amt -= cost


def _top_up(choices: dict[int, list[int]], built: _Built, inputs: RunInputs, *, most: float) -> None:
    """Spends what whole lots left over, a lot at a time in the rung furthest under its share, on a bond it already holds."""
    held, spent = built.held, built.spent
    furthest = [(dollars, year) for year, dollars in spent.items()]
    heapq.heapify(furthest)
    while furthest:
        dollars, year = furthest[0]
        for chosen in choices[year]:
            if not held[chosen]:
                continue
            bond = inputs.bonds[chosen]
            if dollars + bond.cost <= most and held[chosen] < bond.lots and _most(bond, built) >= 1:
                _take(chosen, 1, built, inputs)
                spent[year] = dollars + bond.cost
                heapq.heapreplace(furthest, (spent[year], year))
                break
        else:
            heapq.heappop(furthest)


def _decision(client: Client, inputs: RunInputs, params: Params, held: Ints, *, tey: Floats, in_state: NDArray[np.bool_]) -> Results:
    years = np.arange(client.first, client.last + 1)
    picked = [found[held[found] > 0] for found in (inputs.rungs.get(int(year), np.empty(0, dtype=np.int64)) for year in years)]
    chosen, rung = np.concatenate(picked), np.repeat(years, [len(found) for found in picked])
    lots = held[chosen]
    money = lots * inputs.cost[chosen]
    invested = float(money.sum())
    weight = money / invested
    filled = np.bincount(rung - client.first, weights=money, minlength=len(years))
    share = client.cash / len(years)
    drift = float(np.max(np.abs(filled / share - 1.0)))
    state_weight = np.bincount(inputs.state[chosen], weights=weight, minlength=len(STATES))
    if client.mandate >= 0:
        state_weight[client.mandate] = 0.0
    average = float(tey[chosen] @ weight)
    share_invested = invested / client.cash
    checks = [
        RULES.check("issuer_cap", float(np.bincount(inputs.issuer[chosen], weights=money).max()) / client.cash, params.max_issuer_pct),
        RULES.check("state_cap", float(state_weight.max()) * share_invested, params.max_state_pct),
        RULES.check("amt_cap", float(money[inputs.amt[chosen]].sum()) / client.cash, 0.0 if client.amt_sensitive or not params.allow_amt else params.max_amt_pct),
        RULES.check("de_minimis", float(inputs.cushion[chosen].min()), params.de_minimis_buffer_pts),
        RULES.check("rung_balance", drift, params.max_rung_drift_pct),
        RULES.check("invested", share_invested, params.min_invested_pct),
        RULES.check("min_tey", average, params.min_tey_pct),
    ]
    ids = inputs.bond_ids[chosen]
    face = lots * float(LOT)
    proposals = {
        "proposal_id": [f"{client.portfolio_id}:{bond}" for bond in ids],
        "side": "Buy",
        "bond_id": ids,
        "face_usd": face,
        "limit_price": inputs.offer[chosen],
        "net_money_usd": money,
        "cost_usd": face * inputs.half_spread[chosen] / 100.0,
        "rung": rung,
        "tey": tey[chosen],
    }
    metrics = Metrics(
        invested_usd=invested,
        cash_left_usd=client.cash - invested,
        invested_pct=share_invested,
        tey=average,
        ytw=float(inputs.ytw[chosen] @ weight),
        effective_duration=float(inputs.duration[chosen] @ weight),
        in_state_pct=float(weight[in_state[chosen]].sum()),
        max_rung_drift_pct=drift,
        positions=float(len(chosen)),
        annual_income_usd=float(face @ inputs.coupon[chosen]),
    )
    return Results(
        proposals=proposals,
        ladder_rungs={"rung": years, "target_usd": share, "filled_usd": filled},
        compliance=RULES.table(checks),
        metrics=metrics,
        reasons=_reasons(share_invested, average, params, RULES.failed(checks)),
    )


def _reasons(invested: float, tey: float, params: Params, failed: set[str]) -> list[str]:
    reasons = []
    if "invested" in failed:
        used, least = told_apart(invested, params.min_invested_pct, "%", decimals=1)
        reasons.append(f"whole lots use {used} of the cash, under the {least} that must be invested")
    if "min_tey" in failed:
        pays, asked = told_apart(tey, params.min_tey_pct, "%")
        reasons.append(f"the ladder's tax-equivalent yield is {pays}, under the {asked} asked for")
    return reasons


def describe_views() -> ViewSpec:
    """The model's workspace, as data."""
    return views.view_spec(Params)
