"""Hedges a pension plan's liabilities with long bonds, as far as its funded status says it should.

A plan's benefits are valued on the AA corporate curve, which gives its funded status and its liability's dollar duration
at each key rate. A glide path sets how much of that to hedge: the better funded the plan, the more it has to protect and
the less it needs growth. An integer program then trades STRIPS, long Treasuries and high-grade corporates until the
bonds' dollar durations are the target's at every key rate, for the most yield net of cost, within caps on credit,
issuers, STRIPS and turnover."""

import math
from dataclasses import dataclass
from typing import Annotated, Literal

import numpy as np
import pandas as pd
import trellis
from fi_core.views import ViewSpec
from pydantic import Field
from trellis import Output, Table

from trellis_examples.compliance import Check
from trellis_examples.datasets import trades
from trellis_examples.datasets.curves import DISCOUNT_CURVE
from trellis_examples.datasets.taxables import TAXABLE_UNIVERSE
from trellis_examples.mandate import BREACH, MARGIN
from trellis_examples.meta import owned
from trellis_examples.models.inst_ldi import views
from trellis_examples.models.inst_ldi.analysis import build_analysis_datasets
from trellis_examples.models.inst_ldi.tables import BENEFITS, HOLDINGS, PORTFOLIOS, RULES, CashflowYear, HedgeTrade, LiabilityKrd, Metrics
from trellis_examples.quant.curves import Curve
from trellis_examples.quant.keyrates import KEY_RATES, tracking_error
from trellis_examples.quant.liabilities import Liability, glide, yearly_cash
from trellis_examples.quant.ratings import SCORE
from trellis_examples.quant.trading import TradeProgram, Trades
from trellis_examples.rows import only
from trellis_examples.taxable import MILLION, Bonds, Floats, trade_frame

__all__ = ["Data", "Meta", "Metrics", "Outputs", "Params", "Results", "build_analysis_datasets", "describe_views", "prepare_portfolio", "prepare_run", "solve"]

LOT = 100_000.0
YEARS = 50
"""How far ahead cash flows are compared."""
NEAR_TERM = 5
"""The years of benefits the cash cover rule looks at."""


class Params(trellis.Params):
    glide_from: Annotated[float, Field(ge=0.5, le=0.9)] = 0.75
    """The funded status at which the glide path begins. A plan at or under it hedges the least."""
    glide_to: Annotated[float, Field(ge=0.95, le=1.3)] = 1.05
    """The funded status at which the glide path ends. A plan at or over it hedges the most."""
    least_hedged: Annotated[float, Field(ge=0, le=0.9)] = 0.5
    """The hedge ratio where the glide path begins."""
    most_hedged: Annotated[float, Field(ge=0.9, le=1.2)] = 1.0
    """The hedge ratio where the glide path ends."""
    hedge_tilt: Annotated[float, Field(ge=-0.3, le=0.3)] = 0.0
    """Added to the hedge ratio the glide path sets, for a view on rates: below zero hedges less."""
    hedge_band: Annotated[float, Field(gt=0, le=0.2)] = 0.02
    """How far the hedge ratio may be from its target."""
    krd_penalty_bps: Annotated[float, Field(ge=0, le=200)] = 30.0
    """The yearly return given up to close a year of dollar duration missing at one key rate."""
    min_rating: Literal["AA-", "A-", "BBB+"] = "A-"
    """The lowest rating it buys. AA bonds move with the discount curve; lower ones pay more and move less closely."""
    max_credit_pct: Annotated[float, Field(ge=0, le=1)] = 0.5
    """The most of the matching portfolio in corporate bonds."""
    max_strips_pct: Annotated[float, Field(ge=0, le=1)] = 0.4
    """The most of the matching portfolio in STRIPS."""
    max_issuer_pct: Annotated[float, Field(gt=0, le=0.5)] = 0.06
    """The most of the matching portfolio in one corporate issuer."""
    max_turnover_pct: Annotated[float, Field(gt=0, le=1)] = 0.25
    """The most of the matching portfolio that may be sold."""
    max_cash_pct: Annotated[float, Field(ge=0.001, le=0.2)] = 0.01
    """The most of the matching portfolio left in cash."""
    min_cash_cover: Annotated[float, Field(ge=0, le=1)] = 0.2
    """The least of the next five years' benefits the bonds' own payments should cover. Falling short is a warning."""
    min_piece_usd: Annotated[int, Field(ge=100_000, le=25_000_000)] = 1_000_000
    """The smallest trade, and the smallest position a sale may leave, in face."""


class Data(trellis.Datasets):
    portfolios = PORTFOLIOS
    ldi_holdings = HOLDINGS
    liability_cashflows = BENEFITS
    discount_curve = DISCOUNT_CURVE
    taxable_universe = TAXABLE_UNIVERSE


class Results(trellis.Results):
    proposals = Table(HedgeTrade, key=("proposal_id",))
    liability_krd = Table(LiabilityKrd, key=("tenor",))
    cashflow_match = Table(CashflowYear, key=("year",))
    compliance = Table(Check, key=("rule_id",))


class Outputs(trellis.Outputs):
    orders = Output(trades.orders, to="order_staging")


Meta = owned("Hedges pension liabilities along a funded-status glide path with STRIPS, long Treasuries and high-grade credit")


@dataclass(frozen=True)
class RunInputs:
    bonds: Bonds
    curve: Curve
    cash: Floats
    """What a dollar of face of each bond pays in each year."""


@dataclass(frozen=True)
class PlanCase:
    portfolio_id: str
    growth: float
    cash: float
    face: Floats
    benefits: Floats
    """The benefits due in each year."""
    liability: Liability


def prepare_run(data: Data, params: Params) -> RunInputs:
    universe = data.taxable_universe.sort_values("bond_id", ignore_index=True)
    curve = data.discount_curve.sort_values("years")
    return RunInputs(
        bonds=Bonds.of(universe),
        curve=Curve(tuple(curve["years"].astype(float)), tuple(curve["aa_rate"].astype(float))),
        cash=yearly_cash(universe["coupon"].to_numpy(dtype=np.float64), universe["years"].to_numpy(dtype=np.float64), YEARS),
    )


def prepare_portfolio(data: Data, inputs: RunInputs, params: Params) -> PlanCase:
    row = only(data.portfolios)
    if data.liability_cashflows.empty:
        msg = "it has no benefits to hedge"
        raise trellis.Reject(msg)
    due = np.zeros(max(YEARS, int(data.liability_cashflows["year"].max())))
    due[data.liability_cashflows["year"].to_numpy(dtype=np.int64) - 1] = data.liability_cashflows["benefit_usd"].to_numpy(dtype=np.float64)
    return PlanCase(
        portfolio_id=str(data.portfolio_id),
        growth=row.number("growth_assets_usd"),
        cash=row.number("cash_usd"),
        face=inputs.bonds.held(data.ldi_holdings),
        benefits=due[:YEARS],
        liability=Liability.of(np.arange(1, len(due) + 1, dtype=np.float64), due, inputs.curve),
    )


def hedge_target(funded: float, params: Params) -> float:
    """The hedge ratio the glide path sets at a funded status, with the tilt."""
    return max(glide(funded, begins=params.glide_from, ends=params.glide_to, least=params.least_hedged, most=params.most_hedged) + params.hedge_tilt, 0.0)


def solve(portfolio: PlanCase, inputs: RunInputs, params: Params) -> Results:
    matching = portfolio.cash + float(portfolio.face @ inputs.bonds.full_price)
    if matching <= 0:
        return Results(reasons=["it has no bonds or cash to hedge with"])
    target = hedge_target((matching + portfolio.growth) / portfolio.liability.value, params)
    chosen = _choose(portfolio, inputs, params, matching, target)
    if chosen is None or not (chosen.bought.any() or chosen.sold.any()):
        return Results(reasons=["no trade brings it nearer its hedge"])
    return _decision(portfolio, inputs, params, chosen, matching=matching, target=target)


def _choose(case: PlanCase, inputs: RunInputs, params: Params, matching: float, target: float) -> Trades | None:
    bonds, liability = inputs.bonds, case.liability
    total, owed = matching / MILLION, liability.value / MILLION
    value = bonds.full_price * LOT / MILLION
    spread = bonds.half_spread * bonds.price / 100.0 / bonds.full_price
    credit = ~bonds.is_government
    allowed = (bonds.sleeve == "Treasury") | ((bonds.sleeve == "IG") & (bonds.status == "Clear") & (bonds.score <= SCORE[params.min_rating]))
    piece = math.ceil(params.min_piece_usd / LOT)
    program = TradeProgram(
        value=value,
        held=np.round(case.face / LOT).astype(np.int64),
        most_buy=np.minimum(np.floor(params.max_turnover_pct * total * 1.5 / value), bonds.inventory * 4.0 // LOT) * allowed,
        buy_cost=value * (spread - bonds.expected_return),
        sell_cost=value * (spread + bonds.expected_return),
        sellable=np.ones(len(value), dtype=bool),
        least_buy=piece,
        least_sell=piece,
        least_left=piece,
    )
    cash = case.cash / MILLION
    spend = [*program.buying(1.0 + spread), *program.selling(-(1.0 - spread))]
    program.at_most(spend, cash)
    program.under([(block, -np.asarray(amount)) for block, amount in spend], (params.max_cash_pct - MARGIN) * total - cash, BREACH)
    program.at_most(program.selling(np.ones(len(value))), params.max_turnover_pct * total)
    # the target at each key rate, in millions of dollar-years
    for key, years in enumerate(liability.krd):
        program.aim(bonds.krd[:, key], target * owed * float(years), params.krd_penalty_bps / 1e4)
    whole = owed * liability.duration
    program.keep(bonds.duration, low=(target - params.hedge_band + MARGIN) * whole, high=(target + params.hedge_band - MARGIN) * whole, penalty=BREACH)
    program.keep(credit.astype(np.float64), high=(params.max_credit_pct - MARGIN) * total, penalty=BREACH)
    program.keep((bonds.sector == "STRIPS").astype(np.float64), high=(params.max_strips_pct - MARGIN) * total, penalty=BREACH)
    for issuer in np.unique(bonds.issuer[credit]):
        program.keep((bonds.issuer == issuer).astype(np.float64), high=(params.max_issuer_pct - MARGIN) * total, penalty=BREACH)
    soon = inputs.cash[:, :NEAR_TERM].sum(axis=1) / bonds.full_price
    program.keep(soon, low=params.min_cash_cover * float(case.benefits[:NEAR_TERM].sum()) / MILLION, penalty=0.02)
    return program.trades(gap=2e-3, nodes=40, shortlist=8)


def _decision(case: PlanCase, inputs: RunInputs, params: Params, chosen: Trades, *, matching: float, target: float) -> Results:
    bonds, liability = inputs.bonds, case.liability
    change = (chosen.bought - chosen.sold) * LOT
    face = case.face + change
    cost = float(np.abs(change) * bonds.price / 100.0 @ bonds.half_spread)
    sold = float(chosen.sold * LOT @ bonds.full_price)
    cash = case.cash - float(change @ bonds.full_price) - cost
    assets = matching + case.growth
    before, after = case.face * bonds.full_price, face * bonds.full_price
    owed = liability.value * liability.krd
    was, now = before @ bonds.krd, after @ bonds.krd
    hedge_before, hedge_after = (float(worth @ bonds.duration) / (liability.value * liability.duration) for worth in (before, after))
    credit = ~bonds.is_government
    issuers = pd.Series(after[credit] / matching).groupby(bonds.issuer[credit]).sum()
    paid_before, paid_after = case.face @ inputs.cash, face @ inputs.cash
    cover = float(paid_after[:NEAR_TERM].sum() / case.benefits[:NEAR_TERM].sum()) if case.benefits[:NEAR_TERM].any() else 1.0
    checks = [
        RULES.check("hedge_ratio", abs(hedge_after - target), params.hedge_band),
        RULES.check("credit", float(after[credit].sum() / matching), params.max_credit_pct),
        RULES.check("issuer_cap", float(issuers.max()), params.max_issuer_pct),
        RULES.check("strips", float(after[bonds.sector == "STRIPS"].sum() / matching), params.max_strips_pct),
        RULES.check("cash_cover", cover, params.min_cash_cover),
        RULES.check("turnover", sold / matching, params.max_turnover_pct),
        RULES.check("cash", cash / matching, params.max_cash_pct),
    ]
    proposals, place = trade_frame(case.portfolio_id, bonds, chosen, LOT)
    shift = after - before
    proposals = proposals.assign(dv01_usd=(shift * bonds.duration / 1e4)[place], expected_return=bonds.expected_return[place], weight_change=shift[place] / matching)
    metrics = Metrics(
        assets_usd=assets,
        liabilities_usd=liability.value,
        funded_status=assets / liability.value,
        matching_usd=matching,
        hedge_target=target,
        hedge_ratio_before=hedge_before,
        hedge_ratio=hedge_after,
        surplus_duration_gap=(hedge_after - 1.0) * liability.duration,
        funded_volatility_before=tracking_error((was - assets / liability.value * owed) / liability.value),
        funded_volatility=tracking_error((now - assets / liability.value * owed) / liability.value),
        curve_miss=float(np.abs(now - target * owed).sum() / owed.sum()),
        matching_yield_before=float(before @ bonds.ytm) / matching,
        matching_yield=float(after @ bonds.ytm) / matching,
        credit_carry=float(after @ (bonds.oas - bonds.loss)) / matching,
        credit_pct=float(after[credit].sum() / matching),
        cash_cover=cover,
        turnover_pct=sold / matching,
        cost_usd=cost,
    )
    return Results(
        proposals=proposals,
        liability_krd=pd.DataFrame({"tenor": KEY_RATES, "liability_usd": owed / 1e4, "target_usd": target * owed / 1e4, "before_usd": was / 1e4, "after_usd": now / 1e4}),
        cashflow_match=pd.DataFrame({"year": np.arange(1, YEARS + 1), "benefit_usd": case.benefits, "before_usd": paid_before, "after_usd": paid_after}),
        compliance=RULES.table(checks),
        metrics=metrics,
        reasons=RULES.reasons(checks),
    )


def describe_views() -> ViewSpec:
    """The model's workspace, as data."""
    return views.view_spec(Params)
