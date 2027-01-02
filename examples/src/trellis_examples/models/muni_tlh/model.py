"""Harvests tax losses from muni accounts: sells lots under their basis, and buys in the same breath a different bond of
like duration, state and quality, so the client keeps its market exposure and banks the loss.

The pairs are chosen together, by a small integer program that maximizes the tax saved, less the spread both trades pay,
because a loss is worth less once the gains it can offset are used up, and because a bond sold at a loss anywhere in the
account may not be bought back anywhere else in it."""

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
from trellis_examples.models.muni_tlh import views
from trellis_examples.models.muni_tlh.analysis import build_analysis_datasets
from trellis_examples.models.muni_tlh.tables import LOTS, PORTFOLIOS, RULES, TRADES, HarvestPair, HarvestTrade, LotImpact, Metrics
from trellis_examples.quant.dates import days_since, years_until
from trellis_examples.quant.program import Program
from trellis_examples.quant.ratings import SCORE
from trellis_examples.quant.tax import FEDERAL_LT_RATE, LONG_TERM_DAYS, ORDINARY_OFFSET, WASH_SALE_DAYS, gains_tax, loss_value, opening_gains
from trellis_examples.rows import only

__all__ = ["Data", "Meta", "Metrics", "Outputs", "Params", "Results", "build_analysis_datasets", "describe_views", "prepare_portfolio", "prepare_run", "solve"]

LOT = 5_000
CHOICES = 10
"""How many replacements each lot is offered, the best first."""

type Floats = NDArray[np.float64]
type Flags = NDArray[np.bool_]


class Params(trellis.Params):
    min_loss_pct: Annotated[float, Field(ge=0, le=0.2)] = 0.015
    """The least a lot must be under its basis, as a fraction of it, to be worth a trade."""
    min_loss_usd: Annotated[float, Field(ge=0, le=100_000)] = 1_000.0
    """The least a lot must lose, in dollars."""
    min_tax_alpha_usd: Annotated[float, Field(ge=0, le=250_000)] = 500.0
    """The least the whole harvest must save after its costs. An account that saves less is rejected, and left alone."""
    max_turnover_pct: Annotated[float, Field(gt=0, le=1)] = 0.40
    """The most of the account the harvest may sell."""
    max_duration_gap: Annotated[float, Field(ge=0.1, le=5)] = 1.0
    """How far a replacement's duration may be from the bond it replaces, in years."""
    max_duration_drift: Annotated[float, Field(ge=0.05, le=3)] = 0.25
    """How far the whole account's duration may move, in years."""
    max_rating_drop: Annotated[int, Field(ge=0, le=5)] = 2
    """The most notches a replacement may be rated under the bond it replaces."""
    keep_state: bool = True
    """Replaces a bond of the client's own state only with another of that state, to keep its exemption."""
    de_minimis_buffer_pts: Annotated[float, Field(ge=0, le=5)] = 0.25
    """How far above its de minimis price a replacement must trade, in points."""
    min_coupon_difference: Annotated[float, Field(ge=0, le=0.03)] = 0.0025
    """Two bonds of one obligor are substantially identical unless their coupons differ by this much..."""
    min_maturity_difference: Annotated[float, Field(ge=0, le=10)] = 1.5
    """...and their maturities by this many years."""
    carryforward_value: Annotated[float, Field(ge=0, le=1)] = 0.4
    """What a loss that offsets nothing this year is worth, as a part of what it would save at the long-term rate."""


class Data(trellis.Datasets):
    portfolios = PORTFOLIOS
    tlh_lots = LOTS
    tlh_trades = TRADES
    muni_universe = MUNI_UNIVERSE


class Results(trellis.Results):
    proposals = Table(HarvestTrade, key=("proposal_id",))
    harvest_pairs = Table(HarvestPair, key=("pair_id",))
    tax_lots_impact = Table(LotImpact, key=("lot_id",))
    compliance = Table(Check, key=("rule_id",))


class Outputs(trellis.Outputs):
    orders = Output(trades.orders, to="order_staging")


Meta = owned("Sells muni lots at a loss and replaces each with a bond that is not substantially identical, to save the client tax")


@dataclass(frozen=True)
class Bonds:
    """The universe, as arrays in one order."""

    ids: NDArray[np.object_]
    issuer: NDArray[np.object_]
    state: NDArray[np.object_]
    score: Floats
    amt: Flags
    coupon: Floats
    years: Floats
    price: Floats
    half_spread: Floats
    accrued: Floats
    ytw: Floats
    duration: Floats
    cushion: Floats
    available: Floats

    def identical(self, one: int | NDArray[np.int64], params: Params) -> Flags:
        """Which bonds the tax authorities could call the same as `one`: itself, and its obligor's others unless both
        coupon and maturity are materially different."""
        same = self.issuer == self.issuer[one]
        different = (np.abs(self.coupon - self.coupon[one]) >= params.min_coupon_difference) & (np.abs(self.years - self.years[one]) >= params.min_maturity_difference)
        found = same & ~different
        found[one] = True
        return found


@dataclass(frozen=True)
class Lots:
    ids: list[str]
    bond: NDArray[np.int64]
    """Each lot's bond, by its place in `Bonds`."""
    face: Floats
    basis: Floats
    held_days: NDArray[np.int64]


@dataclass(frozen=True)
class Client:
    home: str
    short_rate: float
    long_rate: float
    income_rate: float
    amt_sensitive: bool
    short: float
    long: float
    """The year's gains so far, after the losses carried in."""


@dataclass(frozen=True)
class Account:
    portfolio_id: str
    client: Client
    lots: Lots
    recently_bought: NDArray[np.int64]
    recently_sold_at_loss: NDArray[np.int64]


def prepare_run(data: Data, params: Params) -> Bonds:
    bonds = data.muni_universe.sort_values("bond_id", ignore_index=True)
    return Bonds(
        ids=bonds["bond_id"].to_numpy(dtype=object),
        issuer=bonds["issuer_id"].to_numpy(dtype=object),
        state=bonds["state"].astype(str).to_numpy(dtype=object),
        score=np.array([SCORE[rating] for rating in bonds["rating"].astype(str)], dtype=np.float64),
        amt=bonds["amt"].to_numpy(dtype=bool),
        coupon=bonds["coupon"].to_numpy(dtype=np.float64),
        years=years_until(bonds["maturity_date"], data.as_of_date),
        price=bonds["price"].to_numpy(dtype=np.float64),
        half_spread=bonds["bid_ask_pts"].to_numpy(dtype=np.float64),
        accrued=bonds["accrued"].to_numpy(dtype=np.float64),
        ytw=bonds["ytw"].to_numpy(dtype=np.float64),
        duration=bonds["effective_duration"].to_numpy(dtype=np.float64),
        cushion=(bonds["price"] - bonds["de_minimis_price"]).to_numpy(dtype=np.float64),
        available=bonds["available_usd"].to_numpy(dtype=np.float64),
    )


def prepare_portfolio(data: Data, inputs: Bonds, params: Params) -> Account:
    row = only(data.portfolios)
    place = {bond: number for number, bond in enumerate(inputs.ids)}
    lots, ledger = data.tlh_lots.sort_values("lot_id"), data.tlh_trades
    if unknown := sorted(set(lots["bond_id"]) - set(place)):
        msg = f"it holds {unknown}, which the universe does not price"
        raise trellis.Reject(msg)
    recent = ledger[days_since(ledger["trade_date"], data.as_of_date) <= WASH_SALE_DAYS]
    state = row.number("state_rate")
    short, long = opening_gains(row.number("short_gains_ytd_usd"), row.number("long_gains_ytd_usd"), row.number("loss_carryforward_usd"))
    bought = [place[bond] for bond in recent.loc[recent["side"] == "Buy", "bond_id"] if bond in place]
    sold = [place[bond] for bond in recent.loc[(recent["side"] == "Sell") & (recent["realized_gain_usd"] < 0), "bond_id"] if bond in place]
    return Account(
        portfolio_id=str(data.portfolio_id),
        client=Client(
            home=row.text("home_state"),
            short_rate=row.number("federal_rate") + row.number("niit_rate") + state,
            long_rate=FEDERAL_LT_RATE + row.number("niit_rate") + state,
            income_rate=row.number("federal_rate") + state,
            amt_sensitive=row.flag("amt_sensitive"),
            short=short,
            long=long,
        ),
        lots=Lots(
            ids=[str(lot) for lot in lots["lot_id"]],
            bond=np.array([place[bond] for bond in lots["bond_id"]], dtype=np.int64),
            face=lots["face_usd"].to_numpy(dtype=np.float64),
            basis=lots["basis_price"].to_numpy(dtype=np.float64),
            held_days=days_since(lots["acquired_date"], data.as_of_date),
        ),
        recently_bought=np.array(bought, dtype=np.int64),
        recently_sold_at_loss=np.array(sold, dtype=np.int64),
    )


@dataclass(frozen=True)
class _Pair:
    lot: int
    bond: int
    face: float
    """The replacement's face: what the sale's proceeds buy, in whole pieces."""
    loss: float
    cost: float


def solve(portfolio: Account, inputs: Bonds, params: Params) -> Results:
    lots, bonds = portfolio.lots, inputs
    held = lots.bond
    value = lots.face * bonds.price[held] / 100.0
    bid = bonds.price[held] - bonds.half_spread[held]
    unrealized = lots.face * (bid - lots.basis) / 100.0
    washed = _washed(portfolio, bonds, params)
    losing = (unrealized <= -params.min_loss_usd) & (bid / lots.basis - 1.0 <= -params.min_loss_pct)
    pairs = _pairs(portfolio, bonds, params, np.flatnonzero(losing & ~washed), unrealized)
    chosen = _choose(portfolio, bonds, params, pairs, float(value.sum()))
    actions = _actions(losing, unrealized, washed, pairs, chosen)
    impact = pd.DataFrame(
        {
            "lot_id": lots.ids,
            "bond_id": bonds.ids[held],
            "term": np.where(lots.held_days > LONG_TERM_DAYS, "Long", "Short"),
            "held_days": lots.held_days,
            "market_value_usd": value,
            "unrealized_usd": unrealized,
            "unrealized_pct": bid / lots.basis - 1.0,
            "action": actions,
        }
    )
    if not chosen:
        why = "no lot is far enough under its basis" if not losing.any() else "every losing lot is a wash sale, has no replacement, or costs more to trade than it saves"
        return Results(tax_lots_impact=impact, reasons=[f"nothing to harvest: {why}"])
    return _decision(portfolio, bonds, params, chosen, impact=impact, harvestable=float(-unrealized[losing].sum()))


def _washed(account: Account, bonds: Bonds, params: Params) -> Flags:
    """The lots a sale at a loss would wash: the client bought the bond, or one much like it, in the last 30 days, by the
    trade ledger or by another lot's date."""
    bought = np.zeros(len(bonds.ids), dtype=bool)
    fresh = account.lots.bond[account.lots.held_days <= WASH_SALE_DAYS]
    for bond in {*account.recently_bought.tolist(), *fresh.tolist()}:
        bought |= bonds.identical(bond, params)
    return bought[account.lots.bond]


def _pairs(account: Account, bonds: Bonds, params: Params, lots: NDArray[np.int64], unrealized: Floats) -> list[_Pair]:
    """Each losing lot beside the bonds that could replace it, the best yields first."""
    banned = np.zeros(len(bonds.ids), dtype=bool)
    for bond in account.recently_sold_at_loss:
        banned |= bonds.identical(int(bond), params)
    allowed = ~banned & (bonds.cushion >= params.de_minimis_buffer_pts) & ~(bonds.amt & account.client.amt_sensitive)
    offer = bonds.price + bonds.half_spread + bonds.accrued
    found = []
    for lot in lots:
        old = account.lots.bond[lot]
        proceeds = account.lots.face[lot] * (bonds.price[old] - bonds.half_spread[old] + bonds.accrued[old]) / 100.0
        face = np.floor(proceeds / offer * 100.0 / LOT) * LOT
        fits = (
            allowed
            & ~bonds.identical(old, params)
            & (np.abs(bonds.duration - bonds.duration[old]) <= params.max_duration_gap)
            & (bonds.score <= bonds.score[old] + params.max_rating_drop)
            & (face >= LOT)
            & (face <= bonds.available)
        )
        if params.keep_state and bonds.state[old] == account.client.home:
            fits &= bonds.state == account.client.home
        in_state = bonds.state == account.client.home
        after_tax = bonds.ytw + in_state * 0.001 - bonds.half_spread / 100.0
        places = np.flatnonzero(fits)
        for bond in places[np.argsort(-after_tax[places], kind="stable")][:CHOICES]:
            cost = (account.lots.face[lot] * bonds.half_spread[old] + face[bond] * bonds.half_spread[bond]) / 100.0
            found.append(_Pair(lot=int(lot), bond=int(bond), face=float(face[bond]), loss=float(-unrealized[lot]), cost=float(cost)))
    return found


def _choose(account: Account, bonds: Bonds, params: Params, pairs: list[_Pair], account_value: float) -> list[_Pair]:
    """The pairs that together save the most, after costs."""
    if not pairs:
        return []
    lots, client, unit = account.lots, account.client, 1_000.0
    loss = np.array([pair.loss for pair in pairs]) / unit
    is_short = np.array([lots.held_days[pair.lot] <= LONG_TERM_DAYS for pair in pairs])
    program = Program()
    pickup = np.array([pair.face * (bonds.ytw[pair.bond] - bonds.ytw[lots.bond[pair.lot]]) for pair in pairs]) / unit
    use = program.switches(len(pairs), cost=np.array([pair.cost for pair in pairs]) / unit - 0.5 * pickup)
    # A dollar of loss is worth most against short-term gains, then long-term, then other income, then carried forward.
    # Only short-term losses count against short-term gains here; the result is measured with the full netting rules.
    against_short = program.amounts(1, cost=-client.short_rate, high=max(client.short, 0.0) / unit)
    against_long = program.amounts(1, cost=-client.long_rate, high=max(client.long, 0.0) / unit)
    against_income = program.amounts(1, cost=-client.income_rate, high=ORDINARY_OFFSET / unit)
    carried = program.amounts(1, cost=-client.long_rate * params.carryforward_value)
    program.at_most([(against_short, 1.0), (use, -loss * is_short)], 0.0)
    program.at_most([(against_short, 1.0), (against_long, 1.0), (against_income, 1.0), (carried, 1.0), (use, -loss)], 0.0)
    values = np.array([lots.face[pair.lot] * bonds.price[lots.bond[pair.lot]] / 100.0 for pair in pairs])
    for lot in {pair.lot for pair in pairs}:
        program.at_most([(use[np.array([pair.lot == lot for pair in pairs])], 1.0)], 1.0)
    program.at_most([(use, values / account_value)], params.max_turnover_pct)
    shift = np.array(
        [pair.face * bonds.price[pair.bond] / 100.0 * bonds.duration[pair.bond] - value * bonds.duration[lots.bond[pair.lot]] for pair, value in zip(pairs, values, strict=True)]
    )
    program.between([(use, shift / account_value)], -params.max_duration_drift, params.max_duration_drift)
    for bond in {pair.bond for pair in pairs}:
        buys = np.array([pair.bond == bond for pair in pairs])
        program.at_most([(use[buys], np.array([pair.face for pair in pairs])[buys] / unit)], bonds.available[bond] / unit)
        # a bond is bought, or one like it sold at a loss, never both
        alike = bonds.identical(bond, params)
        clash = np.array([bool(alike[lots.bond[pair.lot]]) for pair in pairs])
        if clash.any():
            bought = program.switches(1)
            for one in use[buys]:
                program.at_most([(np.array([one]), 1.0), (bought, -1.0)], 0.0)
            for lot in {pair.lot for pair, hit in zip(pairs, clash, strict=True) if hit}:
                program.at_most([(use[np.array([pair.lot == lot for pair in pairs])], 1.0), (bought, 1.0)], 1.0)
    solution = program.solve()
    return [pair for pair, on in zip(pairs, solution[use], strict=True) if on > 0.5] if solution is not None else []


def _actions(losing: Flags, unrealized: Floats, washed: Flags, pairs: list[_Pair], chosen: list[_Pair]) -> list[str]:
    offered, taken = {pair.lot for pair in pairs}, {pair.lot for pair in chosen}
    found = []
    for lot in range(len(losing)):
        if lot in taken:
            found.append("Harvested")
        elif unrealized[lot] >= 0:
            found.append("Held at a gain")
        elif not losing[lot]:
            found.append("Loss too small")
        elif washed[lot]:
            found.append("Wash sale")
        else:
            found.append("Not worth it" if lot in offered else "No replacement")
    return found


def _decision(account: Account, bonds: Bonds, params: Params, chosen: list[_Pair], *, impact: pd.DataFrame, harvestable: float) -> Results:
    lots, client = account.lots, account.client
    lot, new = np.array([pair.lot for pair in chosen]), np.array([pair.bond for pair in chosen])
    old = lots.bond[lot]
    loss, cost, face = np.array([pair.loss for pair in chosen]), np.array([pair.cost for pair in chosen]), np.array([pair.face for pair in chosen])
    short = lots.held_days[lot] <= LONG_TERM_DAYS
    short_loss, long_loss = float(loss[short].sum()), float(loss[~short].sum())
    rates = {"short_rate": client.short_rate, "long_rate": client.long_rate}
    saved = gains_tax(client.short, client.long, **rates) - gains_tax(client.short - short_loss, client.long - long_loss, **rates)
    later = {"long_rate": client.long_rate, "income_rate": client.income_rate, "carry_value": params.carryforward_value}
    carried = loss_value(client.short - short_loss, client.long - long_loss, **later) - loss_value(client.short, client.long, **later)
    alpha = saved + carried - float(cost.sum())
    value = lots.face * bonds.price[lots.bond] / 100.0
    total = float(value.sum())
    bought = face * bonds.price[new] / 100.0
    duration_change = float((bought @ bonds.duration[new] - value[lot] @ bonds.duration[old]) / total)
    in_state_lost = float((value[lot][bonds.state[old] == client.home].sum() - bought[bonds.state[new] == client.home].sum()) / total)
    turnover = float(value[lot].sum()) / total
    weights = loss * np.where(short, client.short_rate, client.long_rate)
    pairs = pd.DataFrame(
        {
            "pair_id": [lots.ids[place] for place in lot],
            "sold_bond_id": bonds.ids[old],
            "bought_bond_id": bonds.ids[new],
            "term": np.where(short, "Short", "Long"),
            "loss_usd": loss,
            "tax_benefit_usd": (saved + carried) * weights / weights.sum(),
            "cost_usd": cost,
            "duration_change": bonds.duration[new] - bonds.duration[old],
            "ytw_change": bonds.ytw[new] - bonds.ytw[old],
        }
    )
    checks = [
        RULES.check("wash_sale_back", float(_washed(account, bonds, params)[lot].sum()), 0.0),
        RULES.check("wash_sale_forward", float(_too_alike(account, bonds, params, old, new)), 0.0),
        RULES.check("de_minimis", float(bonds.cushion[new].min()), params.de_minimis_buffer_pts),
        RULES.check("duration_drift", abs(duration_change), params.max_duration_drift),
        RULES.check("rating_drop", float(max((bonds.score[new] - bonds.score[old]).max(), 0.0)), float(params.max_rating_drop)),
        RULES.check("in_state_drop", max(in_state_lost, 0.0), 0.02 if params.keep_state else 1.0),
        RULES.check("turnover", turnover, params.max_turnover_pct),
        RULES.check("worth_it", alpha, params.min_tax_alpha_usd),
    ]
    metrics = Metrics(
        tax_alpha_usd=alpha,
        tax_saved_usd=saved,
        carried_value_usd=carried,
        cost_usd=float(cost.sum()),
        short_loss_usd=short_loss,
        long_loss_usd=long_loss,
        harvested_pct=float(loss.sum()) / harvestable,
        turnover_pct=turnover,
        alpha_bps=alpha / total,
        duration_change=duration_change,
        ytw_change=float((bought @ bonds.ytw[new] - value[lot] @ bonds.ytw[old]) / total),
        pairs=float(len(chosen)),
        account_usd=total,
    )
    saves, least = told_apart(alpha, params.min_tax_alpha_usd, "$")
    reasons = [f"the harvest saves {saves} after costs, under the {least} that makes it worth trading"] if "worth_it" in RULES.failed(checks) else []
    return Results(
        proposals=_proposals(account, bonds, lot=lot, new=new, face=face, loss=loss),
        harvest_pairs=pairs,
        tax_lots_impact=impact,
        compliance=RULES.table(checks),
        metrics=metrics,
        reasons=reasons,
    )


def _too_alike(account: Account, bonds: Bonds, params: Params, sold: NDArray[np.int64], bought: NDArray[np.int64]) -> int:
    """How many replacements are substantially identical to a bond sold at a loss, in this harvest or the last 30 days."""
    alike = np.zeros(len(bonds.ids), dtype=bool)
    for bond in {*sold.tolist(), *account.recently_sold_at_loss.tolist()}:
        alike |= bonds.identical(bond, params)
    return int(alike[bought].sum())


def _proposals(account: Account, bonds: Bonds, *, lot: NDArray[np.int64], new: NDArray[np.int64], face: Floats, loss: Floats) -> pd.DataFrame:
    lots, old = account.lots, account.lots.bond[lot]
    pair_ids = [lots.ids[place] for place in lot]
    bid, offer = bonds.price[old] - bonds.half_spread[old], bonds.price[new] + bonds.half_spread[new]
    sells = pd.DataFrame(
        {
            "proposal_id": [f"{pair}:S" for pair in pair_ids],
            "side": "Sell",
            "bond_id": bonds.ids[old],
            "face_usd": lots.face[lot],
            "limit_price": bid,
            "net_money_usd": lots.face[lot] * (bid + bonds.accrued[old]) / 100.0,
            "cost_usd": lots.face[lot] * bonds.half_spread[old] / 100.0,
            "pair_id": pair_ids,
            "realized_gain_usd": -loss,
        }
    )
    buys = pd.DataFrame(
        {
            "proposal_id": [f"{pair}:B" for pair in pair_ids],
            "side": "Buy",
            "bond_id": bonds.ids[new],
            "face_usd": face,
            "limit_price": offer,
            "net_money_usd": face * (offer + bonds.accrued[new]) / 100.0,
            "cost_usd": face * bonds.half_spread[new] / 100.0,
            "pair_id": pair_ids,
            "realized_gain_usd": 0.0,
        }
    )
    return pd.concat([sells, buys], ignore_index=True)


def describe_views() -> ViewSpec:
    """The model's workspace, as data."""
    return views.view_spec(Params)
