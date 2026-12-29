"""Invests an insurer's new premium for book yield, counting what capital each bond uses.

Under statutory accounting a bond earns the yield it was bought at until it matures, so new money is where an insurer
sets its income. Every bond is worth its book yield less its expected loss and less the cost of the capital its NAIC
designation requires. An integer program buys the whole lots worth the most, inside a ceiling on C-1 capital and caps on
NAIC 2, issuers and sectors, while the account's assets stay near the duration of its policies."""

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
from trellis_examples.insurance import AlmPoint, Book, RbcLine, alm_points, policy_liability, purchase_yield, rbc_lines
from trellis_examples.mandate import BREACH, MARGIN
from trellis_examples.meta import owned
from trellis_examples.models.ins_new_money import views
from trellis_examples.models.ins_new_money.analysis import build_analysis_datasets
from trellis_examples.models.ins_new_money.tables import HOLDINGS, POLICIES, PORTFOLIOS, RULES, Metrics, NewMoneyTrade
from trellis_examples.quant.liabilities import Liability
from trellis_examples.quant.ratings import SCORE, naic_bucket
from trellis_examples.quant.trading import TradeProgram, Trades
from trellis_examples.rows import only
from trellis_examples.taxable import MILLION, Bonds, Floats, trade_frame

__all__ = ["Data", "Meta", "Metrics", "Outputs", "Params", "Results", "build_analysis_datasets", "describe_views", "prepare_portfolio", "prepare_run", "solve"]

LOT = 100_000.0


class Params(trellis.Params):
    cost_of_capital: Annotated[float, Field(ge=0, le=0.3)] = 0.08
    """What a dollar of capital must earn in a year."""
    capital_multiple: Annotated[float, Field(ge=1, le=8)] = 3.5
    """The dollars of capital held for each dollar of C-1 charge, to keep the RBC ratio the insurer aims for."""
    max_new_c1_pct: Annotated[float, Field(gt=0, le=0.1)] = 0.0075
    """The highest average C-1 charge of the new money, as a share of book value."""
    max_naic2_pct: Annotated[float, Field(ge=0, le=1)] = 0.45
    """The most of the premium in NAIC 2 bonds, those rated BBB."""
    min_rating: Literal["A-", "BBB+", "BBB", "BBB-"] = "BBB"
    """The lowest rating it buys."""
    max_issuer_pct: Annotated[float, Field(gt=0, le=0.5)] = 0.07
    """The most of the premium in one corporate issuer."""
    max_sector_pct: Annotated[float, Field(gt=0, le=1)] = 0.25
    """The most of the premium in one corporate sector, or in mortgages."""
    duration_band: Annotated[float, Field(gt=0, le=3)] = 0.6
    """How far the account's assets may be from its policies in duration, in years."""
    krd_penalty_bps: Annotated[float, Field(ge=0, le=100)] = 5.0
    """The yearly yield given up to close a year of the premium's worth of duration missing at one key rate."""
    min_spread_bps: Annotated[float, Field(ge=0, le=400)] = 80.0
    """The least the new money must yield over the rate policyholders are credited, in basis points."""
    min_invested_pct: Annotated[float, Field(ge=0, le=1)] = 0.98
    """The least of the premium that must be invested."""
    min_piece_usd: Annotated[int, Field(ge=100_000, le=25_000_000)] = 1_000_000
    """The smallest purchase, in face."""


class Data(trellis.Datasets):
    portfolios = PORTFOLIOS
    inflow_holdings = HOLDINGS
    inflow_policies = POLICIES
    discount_curve = DISCOUNT_CURVE
    taxable_universe = TAXABLE_UNIVERSE


class Results(trellis.Results):
    proposals = Table(NewMoneyTrade, key=("proposal_id",))
    rbc_breakdown = Table(RbcLine, key=("naic",))
    alm_profile = Table(AlmPoint, key=("tenor",))
    compliance = Table(Check, key=("rule_id",))


class Outputs(trellis.Outputs):
    orders = Output(trades.orders, to="order_staging")


Meta = owned("Invests insurance premium for the most book yield net of the C-1 capital it uses, inside NAIC, issuer and duration limits")


@dataclass(frozen=True)
class Insurer:
    portfolio_id: str
    surplus: float
    crediting: float
    c1_budget: float
    premium: float
    book: Book
    liability: Liability


def prepare_run(data: Data, params: Params) -> Bonds:
    return Bonds.of(data.taxable_universe)


def prepare_portfolio(data: Data, inputs: Bonds, params: Params) -> Insurer:
    row = only(data.portfolios)
    if data.inflow_policies.empty:
        msg = "it has no policy cash flows to match"
        raise trellis.Reject(msg)
    return Insurer(
        portfolio_id=str(data.portfolio_id),
        surplus=row.number("surplus_usd"),
        crediting=row.number("crediting_rate"),
        c1_budget=row.number("c1_budget_usd"),
        premium=row.number("premium_usd"),
        book=Book.of(inputs, data.inflow_holdings),
        liability=policy_liability(data.inflow_policies, data.discount_curve),
    )


def capital_adjusted(bonds: Bonds, params: Params) -> Floats:
    """What a bond bought now earns on its cost, less expected loss and the cost of the capital it uses."""
    return purchase_yield(bonds) - bonds.loss - params.cost_of_capital * params.capital_multiple * bonds.c1


def solve(portfolio: Insurer, inputs: Bonds, params: Params) -> Results:
    chosen = _choose(portfolio, inputs, params)
    if chosen is None or not chosen.bought.any():
        return Results(reasons=[f"no purchase of ${params.min_piece_usd:,} or more fits its premium and its limits"])
    return _decision(portfolio, inputs, params, chosen)


def _choose(insurer: Insurer, bonds: Bonds, params: Params) -> Trades | None:
    premium = insurer.premium / MILLION
    value = bonds.full_price * LOT / MILLION
    # the cost of a lot, and its book value, which leaves out the accrued interest
    paid = (bonds.offer + bonds.accrued) / 100.0 / bonds.full_price
    booked = bonds.offer / 100.0 / bonds.full_price
    allowed = np.isin(bonds.sleeve, ["Treasury", "Agency", "MBS", "IG"]) & (bonds.sector != "STRIPS") & (bonds.status == "Clear") & (bonds.score <= SCORE[params.min_rating])
    piece = math.ceil(params.min_piece_usd / LOT)
    nothing = np.zeros(len(value))
    program = TradeProgram(
        value=value,
        held=np.zeros(len(value), dtype=np.int64),
        most_buy=np.minimum(np.floor(premium / (paid * value)), bonds.inventory // LOT) * allowed,
        buy_cost=-value * booked * capital_adjusted(bonds, params),
        sell_cost=nothing,
        sellable=np.zeros(len(value), dtype=bool),
        least_buy=piece,
    )
    program.at_most(program.buying(paid), premium)
    # one dollar of C-1 capital is large beside a dollar of book value, so both sides are in hundredths
    program.keep(booked * bonds.c1 * 100.0, high=(params.max_new_c1_pct - 2e-6) * 100.0 * premium * params.min_invested_pct, penalty=BREACH)
    room = (insurer.c1_budget - float(insurer.book.value @ bonds.c1)) / MILLION
    program.keep(booked * bonds.c1 * 100.0, high=room * 100.0 - 1e-4, penalty=BREACH)
    naic2 = np.array([naic_bucket(naic) == 2 for naic in bonds.naic])
    program.keep(booked * naic2, high=(params.max_naic2_pct - MARGIN) * premium, penalty=BREACH)
    company = ~bonds.is_government
    for issuer in np.unique(bonds.issuer[company]):
        program.keep(booked * (bonds.issuer == issuer), high=(params.max_issuer_pct - MARGIN) * premium, penalty=BREACH)
    for sector in np.unique(bonds.sector[company | (bonds.sleeve == "MBS")]):
        program.keep(booked * (bonds.sector == sector), high=(params.max_sector_pct - MARGIN) * premium, penalty=BREACH)
    held = insurer.book.face * bonds.full_price / MILLION
    owed, assets = insurer.liability.value / MILLION, float(held.sum()) + premium
    needed = owed * insurer.liability.duration - float(held @ bonds.duration)
    band = (params.duration_band - 1e-3) * assets
    program.keep(bonds.duration, low=needed - band, high=needed + band, penalty=BREACH)
    for key, years in enumerate(insurer.liability.krd):
        program.aim(bonds.krd[:, key], owed * float(years) - float(held @ bonds.krd[:, key]), params.krd_penalty_bps / 1e4)
    return program.trades()


def _decision(insurer: Insurer, bonds: Bonds, params: Params, chosen: Trades) -> Results:
    face = chosen.bought * LOT
    booked = face * bonds.offer / 100.0
    spent = float(booked.sum() + face @ bonds.accrued / 100.0)
    old, bought = insurer.book.value, float(booked.sum())
    charge = booked * bonds.c1
    mix = booked / bought
    earned = purchase_yield(bonds)
    book_yield, loss = float(mix @ earned), float(mix @ bonds.loss)
    net = book_yield - insurer.crediting - loss
    before, after = insurer.book.face * bonds.full_price, (insurer.book.face + face) * bonds.full_price
    assets = float(before.sum()) + insurer.premium
    owed = insurer.liability.value * insurer.liability.duration
    gap_before, gap = ((float(worth @ bonds.duration) - owed) / assets for worth in (before, after))
    company = ~bonds.is_government
    issuers = pd.Series(booked[company] / insurer.premium).groupby(bonds.issuer[company]).sum()
    grouped = company | (bonds.sleeve == "MBS")
    sectors = pd.Series(booked[grouped] / insurer.premium).groupby(bonds.sector[grouped]).sum()
    naic2 = np.array([naic_bucket(naic) == 2 for naic in bonds.naic])
    c1_total = float((old + booked) @ bonds.c1)
    checks = [
        RULES.check("invested", spent / insurer.premium, params.min_invested_pct),
        RULES.check("spread", book_yield - insurer.crediting, params.min_spread_bps / 1e4),
        RULES.check("new_c1", float(charge.sum()) / bought, params.max_new_c1_pct),
        RULES.check("c1_budget", c1_total, insurer.c1_budget),
        RULES.check("naic2", float(booked[naic2].sum()) / insurer.premium, params.max_naic2_pct),
        RULES.check("issuer_cap", float(issuers.max()), params.max_issuer_pct),
        RULES.check("sector_cap", float(sectors.max()), params.max_sector_pct),
        RULES.check("duration_gap", abs(gap), params.duration_band),
        RULES.check("min_piece", float(face[face > 0].min()), float(params.min_piece_usd)),
    ]
    proposals, place = trade_frame(insurer.portfolio_id, bonds, chosen, LOT)
    held_capital = params.capital_multiple * bonds.c1
    on_capital = np.divide(earned - insurer.crediting - bonds.loss, held_capital, out=np.full(len(earned), np.nan), where=held_capital > 0)
    proposals = proposals.assign(
        book_yield=earned[place],
        naic=bonds.naic[place],
        c1_charge_usd=charge[place],
        capital_adjusted_yield=capital_adjusted(bonds, params)[place],
        return_on_capital=on_capital[place],
        weight=booked[place] / insurer.premium,
    )
    income = float(old @ insurer.book.yields)
    metrics = Metrics(
        premium_usd=insurer.premium,
        invested_usd=spent,
        book_yield=book_yield,
        spread_over_crediting=book_yield - insurer.crediting,
        capital_adjusted_yield=float(mix @ capital_adjusted(bonds, params)),
        expected_loss=loss,
        new_c1_usd=float(charge.sum()),
        new_c1_pct=float(charge.sum()) / bought,
        return_on_capital=net * bought / max(params.capital_multiple * float(charge.sum()), 1.0),
        naic2_pct=float(booked[naic2].sum()) / insurer.premium,
        account_book_usd=float(old.sum()) + bought,
        account_yield_before=income / max(float(old.sum()), 1.0),
        account_yield=(income + float(booked @ earned)) / (float(old.sum()) + bought),
        c1_budget_used=c1_total / insurer.c1_budget,
        surplus_to_c1=insurer.surplus / max(c1_total, 1.0),
        duration_gap_before=gap_before,
        duration_gap=gap,
        purchases=float(len(place)),
    )
    return Results(
        proposals=proposals,
        rbc_breakdown=rbc_lines(bonds, old, old + booked),
        alm_profile=alm_points(bonds, insurer.liability, before, after),
        compliance=RULES.frame(checks),
        metrics=metrics,
        reasons=RULES.reasons(checks),
    )


def describe_views() -> ViewSpec:
    """The model's workspace, as data."""
    return views.view_spec(Params)
