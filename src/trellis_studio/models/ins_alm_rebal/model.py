"""Rebalances an insurer's general account for book yield and duration, within what it may realize and the capital it has.

A sale does three things to statutory accounts. It gives up the bond's book yield. It realizes the gap between its price
and its amortized cost, which goes to the interest maintenance reserve where rates caused it, and is returned to income
over the bond's remaining life, or to the asset valuation reserve where credit did, and takes from surplus. And it frees
the C-1 capital the bond used. A purchase locks in today's yield and uses capital of its own.

An integer program weighs those for every bond at once. Interest and credit losses have separate budgets, the C-1 charge
has a ceiling, and assets are drawn to the policies' duration at each key rate. In `de_risk_sell_only` it only sells, to
free a set share of the C-1 charge at the least loss."""

import math
from dataclasses import dataclass
from typing import Annotated, Literal

import numpy as np
import pandas as pd
import trellis
from numpy.typing import NDArray
from pydantic import Field
from trellis import Output, Table

from trellis_studio.compliance import Check
from trellis_studio.datasets import trades
from trellis_studio.datasets.curves import DISCOUNT_CURVE
from trellis_studio.datasets.taxables import TAXABLE_UNIVERSE
from trellis_studio.insurance import AlmPoint, Book, RbcLine, alm_points, policy_liability, purchase_yield, rbc_lines
from trellis_studio.mandate import BREACH, MARGIN
from trellis_studio.meta import owned
from trellis_studio.models.ins_alm_rebal import views
from trellis_studio.models.ins_alm_rebal.analysis import build_analysis_datasets
from trellis_studio.models.ins_alm_rebal.tables import HOLDINGS, POLICIES, PORTFOLIOS, RULES, Metrics, RebalanceTrade, StatutoryImpact
from trellis_studio.quant.liabilities import Liability
from trellis_studio.quant.ratings import SCORE, goes_to_avr, naic_bucket
from trellis_studio.quant.trading import TradeProgram, Trades
from trellis_studio.rows import only
from trellis_studio.taxable import MILLION, Bonds, Floats, trade_frame
from trellis_studio.views import ViewSpec

__all__ = ["Data", "Meta", "Metrics", "Outputs", "Params", "Results", "build_analysis_datasets", "describe_views", "prepare_portfolio", "prepare_run", "solve"]

LOT = 100_000.0
AVR_YEARS = 5.0
"""The years over which the program counts a credit-related loss against income. It takes from surplus at once."""
MISSED_RELEASE = 5.0
"""What a dollar short of the capital a de-risking must free costs the program."""

type Flags = NDArray[np.bool_]


class Params(trellis.Params):
    mode: Literal["rebalance", "de_risk_sell_only"] = "rebalance"
    """`rebalance` sells and buys. `de_risk_sell_only` only sells, to free C-1 capital, and leaves the proceeds in cash."""
    imr_budget_scale: Annotated[float, Field(ge=0, le=3)] = 1.0
    """The share of the account's budget for interest-related losses that may be used."""
    avr_budget_scale: Annotated[float, Field(ge=0, le=3)] = 1.0
    """The share of the account's budget for credit-related losses that may be used."""
    reserve_rule: Literal["designation", "category_2028"] = "designation"
    """What makes a gain or loss credit-related. `designation` is the rule in force: a change of more than one NAIC
    designation since purchase. `category_2028` is the one adopted for 2028: a loss after a fall of more than three
    designation categories."""
    max_negative_imr_pct: Annotated[float, Field(ge=0, le=0.5)] = 0.10
    """The most a negative IMR may be, as a share of surplus, for all of it to count as an asset."""
    c1_ceiling: Annotated[float, Field(ge=0.5, le=1.5)] = 1.0
    """The share of the account's C-1 budget that may be used."""
    c1_release_pct: Annotated[float, Field(ge=0, le=0.6)] = 0.08
    """When de-risking, the least of the C-1 charge the sales must free."""
    cost_of_capital: Annotated[float, Field(ge=0, le=0.3)] = 0.08
    """What a dollar of capital must earn in a year."""
    capital_multiple: Annotated[float, Field(ge=1, le=8)] = 3.5
    """The dollars of capital held for each dollar of C-1 charge."""
    duration_band: Annotated[float, Field(gt=0, le=3)] = 0.5
    """How far the assets may be from the policies in duration, in years."""
    krd_penalty_bps: Annotated[float, Field(ge=0, le=100)] = 8.0
    """The yearly yield given up to close a year of duration missing at one key rate."""
    max_turnover_pct: Annotated[float, Field(gt=0, le=1)] = 0.10
    """The most of the account that may be sold."""
    max_naic2_pct: Annotated[float, Field(ge=0, le=1)] = 0.35
    """The most of the account in NAIC 2 bonds, at book value."""
    max_below_ig_pct: Annotated[float, Field(ge=0, le=1)] = 0.03
    """The most of the account in NAIC 3 to 6, at book value."""
    max_issuer_pct: Annotated[float, Field(gt=0, le=0.5)] = 0.06
    """The most of the account in one corporate issuer, at book value."""
    max_cash_pct: Annotated[float, Field(ge=0.001, le=0.3)] = 0.01
    """The most of the account left in cash by a rebalance."""
    min_piece_usd: Annotated[int, Field(ge=100_000, le=25_000_000)] = 2_000_000
    """The smallest trade, and the smallest position a sale may leave, in face."""


class Data(trellis.Datasets):
    portfolios = PORTFOLIOS
    alm_holdings = HOLDINGS
    alm_policies = POLICIES
    discount_curve = DISCOUNT_CURVE
    taxable_universe = TAXABLE_UNIVERSE


class Results(trellis.Results):
    proposals = Table(RebalanceTrade, key=("proposal_id",))
    statutory_impact = Table(StatutoryImpact, key=("bond_id",))
    rbc_breakdown = Table(RbcLine, key=("naic",))
    alm_profile = Table(AlmPoint, key=("tenor",))
    compliance = Table(Check, key=("rule_id",))


class Outputs(trellis.Outputs):
    orders = Output(trades.orders, to="order_staging")


Meta = owned("Rebalances an insurer's general account for book yield and duration within IMR, AVR and C-1 budgets")


@dataclass(frozen=True)
class Insurer:
    portfolio_id: str
    surplus: float
    c1_budget: float
    cash: float
    imr_balance: float
    imr_budget: float
    avr_budget: float
    gain_budget: float
    book: Book
    liability: Liability


@dataclass(frozen=True)
class Sales:
    """What selling all of each bond held would do, per dollar of its market value, in the universe's order."""

    gain: Floats
    credit: Flags
    """Whether that gain or loss is credit-related, and so goes to the AVR."""
    income: Floats
    """The change in a year's statutory income: the book yield given up, and the IMR's release."""
    book: Floats
    """Book value."""


def prepare_run(data: Data, params: Params) -> Bonds:
    return Bonds.of(data.taxable_universe)


def prepare_portfolio(data: Data, inputs: Bonds, params: Params) -> Insurer:
    row = only(data.portfolios)
    if data.alm_holdings.empty:
        msg = "it holds nothing to rebalance"
        raise trellis.Reject(msg)
    if data.alm_policies.empty:
        msg = "it has no policy cash flows to match"
        raise trellis.Reject(msg)
    return Insurer(
        portfolio_id=str(data.portfolio_id),
        surplus=row.number("surplus_usd"),
        c1_budget=row.number("c1_budget_usd"),
        cash=row.number("cash_usd"),
        imr_balance=row.number("imr_balance_usd"),
        imr_budget=row.number("imr_loss_budget_usd"),
        avr_budget=row.number("avr_loss_budget_usd"),
        gain_budget=row.number("gain_budget_usd"),
        book=Book.of(inputs, data.alm_holdings),
        liability=policy_liability(data.alm_policies, data.discount_curve),
    )


def sales(book: Book, bonds: Bonds, params: Params) -> Sales:
    """What selling each bond at the bid does to the statutory accounts."""
    points = bonds.bid - book.price
    credit = np.array([goes_to_avr(float(gain), bought, str(now), params.reserve_rule) for gain, bought, now in zip(points, book.purchase_naic, bonds.naic, strict=True)])
    worth = bonds.full_price * 100.0
    gain, cost = points / worth, book.price / worth
    release = np.where(credit, 0.0, gain / np.maximum(bonds.years, 1.0))
    return Sales(gain=gain, credit=credit, income=release - cost * book.yields, book=cost)


def solve(portfolio: Insurer, inputs: Bonds, params: Params) -> Results:
    chosen = _choose(portfolio, inputs, params)
    if chosen is None or not (chosen.bought.any() or chosen.sold.any()):
        return Results(reasons=["no trade adds to its income or closes its duration gap within its budgets"])
    return _decision(portfolio, inputs, params, chosen)


def _choose(insurer: Insurer, bonds: Bonds, params: Params) -> Trades | None:
    selling_only = params.mode == "de_risk_sell_only"
    value = bonds.full_price * LOT / MILLION
    held = np.round(insurer.book.face / LOT).astype(np.int64)
    sale = sales(insurer.book, bonds, params)
    total = float(held @ value) + insurer.cash / MILLION
    booked = bonds.offer / 100.0 / bonds.full_price
    paid = (bonds.offer + bonds.accrued) / 100.0 / bonds.full_price
    got = (bonds.bid + bonds.accrued) / 100.0 / bonds.full_price
    capital = params.cost_of_capital * params.capital_multiple * bonds.c1
    allowed = np.isin(bonds.sleeve, ["Treasury", "Agency", "MBS", "IG"]) & (bonds.sector != "STRIPS") & (bonds.status == "Clear") & (bonds.score <= SCORE["BBB"])
    piece = math.ceil(params.min_piece_usd / LOT)
    program = TradeProgram(
        value=value,
        held=held,
        most_buy=np.minimum(np.floor(params.max_turnover_pct * total * 1.2 / value), bonds.inventory * 2.0 // LOT) * (allowed & (not selling_only)),
        buy_cost=-value * booked * (purchase_yield(bonds) - bonds.loss - capital),
        sell_cost=-value * (sale.income + np.where(sale.credit, sale.gain / AVR_YEARS, 0.0) + bonds.loss + capital * sale.book),
        sellable=np.ones(len(value), dtype=bool),
        least_buy=piece,
        least_sell=piece,
        least_left=piece,
    )
    cash = insurer.cash / MILLION
    spend = [*program.buying(paid), *program.selling(-got)]
    program.at_most(spend, cash)
    if not selling_only:
        program.under([(block, -np.asarray(amount)) for block, amount in spend], (params.max_cash_pct - MARGIN) * total - cash, BREACH)
    program.at_most(program.selling(np.ones(len(value))), params.max_turnover_pct * total)
    _hold_budgets(program, insurer, sale, params)
    _hold_capital(program, insurer, bonds, params, sale=sale, booked=booked)
    owed = insurer.liability.value / MILLION
    middle, band = owed * insurer.liability.duration, (params.duration_band - 1e-3) * total
    program.keep(bonds.duration, low=middle - band, high=middle + band, penalty=BREACH / 10.0)
    for key, years in enumerate(insurer.liability.krd):
        program.aim(bonds.krd[:, key], owed * float(years), params.krd_penalty_bps / 1e4)
    return program.trades(gap=2e-3, nodes=80, shortlist=10)


def _hold_budgets(program: TradeProgram, insurer: Insurer, sale: Sales, params: Params) -> None:
    """Keeps what is realized inside the budgets: a net loss in each reserve, a net gain in both, and a negative IMR."""
    interest = min(params.imr_budget_scale * insurer.imr_budget, max(insurer.imr_balance + params.max_negative_imr_pct * insurer.surplus, 0.0)) / MILLION
    program.at_most(program.selling(np.where(sale.credit, 0.0, -sale.gain)), interest)
    program.at_most(program.selling(np.where(sale.credit, -sale.gain, 0.0)), params.avr_budget_scale * insurer.avr_budget / MILLION)
    program.at_most(program.selling(sale.gain), insurer.gain_budget / MILLION)


def _hold_capital(program: TradeProgram, insurer: Insurer, bonds: Bonds, params: Params, *, sale: Sales, booked: Floats) -> None:
    """Keeps the account's book value inside its capital and credit limits. A bond bought is booked at its cost, and one
    sold leaves at its amortized cost."""
    now = insurer.book.value / MILLION
    total = float(now.sum())

    def keep(per_book: Floats, high: float, penalty: float = BREACH) -> None:
        terms = [*program.buying(booked * per_book), *program.selling(-sale.book * per_book)]
        program.under(terms, high - float(now @ per_book), penalty)

    used = float(now @ bonds.c1)
    # in hundredths, since a dollar of C-1 capital is large beside a dollar of book value
    keep(bonds.c1 * 100.0, params.c1_ceiling * insurer.c1_budget / MILLION * 100.0 - 1e-3)
    if params.mode == "de_risk_sell_only":
        keep(bonds.c1 * 100.0, (1.0 - params.c1_release_pct) * used * 100.0 - 1e-3, MISSED_RELEASE)
    bucket = np.array([naic_bucket(naic) for naic in bonds.naic])
    keep((bucket == 2).astype(np.float64), (params.max_naic2_pct - MARGIN * 5.0) * total)
    keep((bucket > 2).astype(np.float64), (params.max_below_ig_pct - MARGIN * 5.0) * total)
    company = ~bonds.is_government
    for issuer in np.unique(bonds.issuer[company]):
        keep((bonds.issuer == issuer).astype(np.float64), (params.max_issuer_pct - MARGIN * 5.0) * total)


def _decision(insurer: Insurer, bonds: Bonds, params: Params, chosen: Trades) -> Results:
    book, sale = insurer.book, sales(insurer.book, bonds, params)
    sold, bought = chosen.sold * LOT, chosen.bought * LOT
    gone, new = sold * bonds.full_price, bought * bonds.offer / 100.0
    old, after_book = book.value, book.value - sold * book.price / 100.0 + new
    gain = gone * sale.gain
    imr, avr = float(gain[~sale.credit].sum()), float(gain[sale.credit].sum())
    earned = purchase_yield(bonds)
    income = gone * sale.income + new * earned
    c1_change = new * bonds.c1 - sold * book.price / 100.0 * bonds.c1
    loss_change = float(new @ bonds.loss - gone @ bonds.loss)
    before, after = book.face * bonds.full_price, (book.face - sold + bought) * bonds.full_price
    total = float(before.sum()) + insurer.cash
    cost = float((sold + bought) * bonds.price / 100.0 @ bonds.half_spread)
    cash = insurer.cash + float(sold @ (bonds.bid + bonds.accrued) - bought @ (bonds.offer + bonds.accrued)) / 100.0
    owed = insurer.liability.value * insurer.liability.duration
    gap_before, gap = ((float(worth @ bonds.duration) - owed) / total for worth in (before, after))
    c1_before, c1_after = float(old @ bonds.c1), float(after_book @ bonds.c1)
    checks = _checks(insurer, bonds, params, after_book, imr=imr, avr=avr, c1_before=c1_before, c1_after=c1_after, gap=gap, turnover=float(gone.sum()) / total, cash=cash / total)
    proposals, place = trade_frame(insurer.portfolio_id, bonds, chosen, LOT)
    sells = (proposals["side"] == "Sell").to_numpy()
    proposals = proposals.assign(
        book_yield=np.where(sells, book.yields[place], earned[place]),
        naic=bonds.naic[place],
        realized_gain_usd=np.where(sells, gain[place], 0.0),
        income_change_usd=income[place],
        c1_change_usd=c1_change[place],
    )
    lines = np.flatnonzero(sold)
    release = np.where(sale.credit, 0.0, gain / np.maximum(bonds.years, 1.0))
    impact = pd.DataFrame(
        {
            "bond_id": bonds.ids[lines],
            "reserve": np.where(sale.credit[lines], "AVR", "IMR"),
            "purchase_naic": [book.purchase_naic[line] for line in lines],
            "naic": bonds.naic[lines],
            "book_price": book.price[lines],
            "sale_price": bonds.bid[lines],
            "book_usd": sold[lines] * book.price[lines] / 100.0,
            "proceeds_usd": sold[lines] * bonds.bid[lines] / 100.0,
            "realized_gain_usd": gain[lines],
            "release_years": np.where(sale.credit[lines], 0.0, np.maximum(bonds.years[lines], 1.0)),
            "yearly_release_usd": release[lines],
            "c1_released_usd": sold[lines] * book.price[lines] / 100.0 * bonds.c1[lines],
        }
    )
    income_change = float(income.sum())
    metrics = Metrics(
        book_usd=float(after_book.sum()),
        book_yield_before=float(old @ book.yields / old.sum()),
        book_yield=float(((old - sold * book.price / 100.0) @ book.yields + new @ earned) / after_book.sum()),
        income_change_usd=income_change,
        net_benefit_usd=income_change - loss_change - params.cost_of_capital * params.capital_multiple * (c1_after - c1_before),
        imr_change_usd=imr,
        avr_change_usd=avr,
        imr_budget_used=max(0.0, -imr) / max(params.imr_budget_scale * insurer.imr_budget, 1.0),
        avr_budget_used=max(0.0, -avr) / max(params.avr_budget_scale * insurer.avr_budget, 1.0),
        imr_to_surplus=(insurer.imr_balance + imr) / insurer.surplus,
        c1_before_usd=c1_before,
        c1_after_usd=c1_after,
        c1_budget_used=c1_after / insurer.c1_budget,
        duration_gap_before=gap_before,
        duration_gap=gap,
        surplus_at_risk_before=abs(gap_before) * total * 0.01 / insurer.surplus,
        surplus_at_risk=abs(gap) * total * 0.01 / insurer.surplus,
        naic2_pct=float(after_book[np.array([naic_bucket(naic) == 2 for naic in bonds.naic])].sum() / after_book.sum()),
        turnover_pct=float(gone.sum()) / total,
        cost_usd=cost,
    )
    return Results(
        proposals=proposals,
        statutory_impact=impact,
        rbc_breakdown=rbc_lines(bonds, old, np.where(after_book > 1.0, after_book, 0.0)),
        alm_profile=alm_points(bonds, insurer.liability, before, after),
        compliance=RULES.frame(checks),
        metrics=metrics,
        reasons=RULES.reasons(checks),
    )


def _checks(
    insurer: Insurer, bonds: Bonds, params: Params, book: Floats, *, imr: float, avr: float, c1_before: float, c1_after: float, gap: float, turnover: float, cash: float
) -> list[tuple[str, str, float, float]]:
    total = float(book.sum())
    bucket = np.array([naic_bucket(naic) for naic in bonds.naic])
    company = ~bonds.is_government
    issuers = pd.Series(book[company] / total).groupby(bonds.issuer[company]).sum()
    selling_only = params.mode == "de_risk_sell_only"
    checks = [
        RULES.check("imr_loss", max(0.0, -imr), params.imr_budget_scale * insurer.imr_budget),
        RULES.check("avr_loss", max(0.0, -avr), params.avr_budget_scale * insurer.avr_budget),
        RULES.check("gains", max(imr + avr, 0.0), insurer.gain_budget),
        RULES.check("negative_imr", max(-(insurer.imr_balance + imr) / insurer.surplus, 0.0), params.max_negative_imr_pct),
        RULES.check("c1_budget", c1_after, params.c1_ceiling * insurer.c1_budget),
        RULES.check("duration_gap", abs(gap), params.duration_band),
        RULES.check("naic2", float(book[bucket == 2].sum()) / total, params.max_naic2_pct),
        RULES.check("below_ig", float(book[bucket > 2].sum()) / total, params.max_below_ig_pct),
        RULES.check("issuer_cap", float(issuers.max()), params.max_issuer_pct),
        RULES.check("turnover", turnover, params.max_turnover_pct),
    ]
    if selling_only:
        return [*checks, RULES.check("c1_release", 1.0 - c1_after / max(c1_before, 1.0), params.c1_release_pct)]
    return [*checks, RULES.check("cash", cash, params.max_cash_pct)]


def describe_views() -> ViewSpec:
    """The model's workspace, as data."""
    return views.view_spec(Params)
