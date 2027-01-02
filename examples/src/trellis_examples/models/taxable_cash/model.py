"""Invests a taxable account's cash across Treasuries, agencies and investment-grade corporates.

Every bond is worth its expected return over a year: its yield, and what it gains from rolling down the curve, less
expected credit loss and the cost of buying it. An integer program buys the whole lots that earn the most while the
account, with what it already holds, is drawn to its benchmark at every key rate and kept inside its limits."""

from dataclasses import dataclass
from typing import Annotated, Literal

import numpy as np
import trellis
from fi_core.views import ViewSpec
from pydantic import Field
from trellis import Output, Table

from trellis_examples.compliance import Check
from trellis_examples.datasets import trades
from trellis_examples.datasets.benchmarks import BENCHMARK_SECTORS, BENCHMARKS
from trellis_examples.datasets.taxables import TAXABLE_UNIVERSE
from trellis_examples.mandate import Limits
from trellis_examples.meta import owned
from trellis_examples.models.taxable_cash import views
from trellis_examples.models.taxable_cash.analysis import build_analysis_datasets
from trellis_examples.models.taxable_cash.tables import HOLDINGS, PORTFOLIOS, RULES, CashTrade, Metrics
from trellis_examples.quant.ratings import SCORE
from trellis_examples.quant.trading import TradeProgram, Trades
from trellis_examples.rows import only
from trellis_examples.taxable import MILLION, Bonds, Exposure, Flags, Floats, KrdPoint, SectorWeight, benchmark_exposures, krd_profile, sector_weights, trade_frame

__all__ = ["Data", "Meta", "Metrics", "Outputs", "Params", "Results", "build_analysis_datasets", "describe_views", "prepare_portfolio", "prepare_run", "solve"]

LOT = 5_000.0


class Params(trellis.Params):
    min_rating: Literal["AA-", "A-", "BBB+", "BBB", "BBB-"] = "BBB"
    """The lowest rating it buys."""
    krd_penalty_bps: Annotated[float, Field(ge=0, le=200)] = 15.0
    """The yearly return given up to close a year of gap to the benchmark at one key rate. Higher tracks the curve more
    closely; lower reaches for yield and roll-down."""
    duration_band: Annotated[float, Field(gt=0, le=3)] = 0.35
    """How far the account's duration may be from its benchmark's, in years."""
    max_dts_ratio: Annotated[float, Field(ge=0.25, le=3)] = 1.5
    """The most credit risk, duration times spread, as a multiple of the benchmark's."""
    max_issuer_pct: Annotated[float, Field(gt=0, le=0.5)] = 0.06
    """The most of the account in one corporate issuer."""
    sector_band_pct: Annotated[float, Field(ge=0, le=0.5)] = 0.08
    """How far a corporate sector may be over its benchmark weight."""
    min_lot_usd: Annotated[int, Field(ge=5_000, le=500_000)] = 25_000
    """The smallest purchase, in face."""
    min_invested_pct: Annotated[float, Field(ge=0, le=1)] = 0.98
    """The least of the cash that must be invested."""


class Data(trellis.Datasets):
    portfolios = PORTFOLIOS
    cash_holdings = HOLDINGS
    taxable_universe = TAXABLE_UNIVERSE
    benchmarks = BENCHMARKS
    benchmark_sectors = BENCHMARK_SECTORS


class Results(trellis.Results):
    proposals = Table(CashTrade, key=("proposal_id",))
    krd_profile = Table(KrdPoint, key=("tenor",))
    sector_allocation = Table(SectorWeight, key=("sector",))
    compliance = Table(Check, key=("rule_id",))


class Outputs(trellis.Outputs):
    orders = Output(trades.orders, to="order_staging")


Meta = owned("Invests a taxable account's cash for yield and roll-down while tracking its benchmark's curve, sectors and credit risk")


@dataclass(frozen=True)
class RunInputs:
    bonds: Bonds
    benchmarks: dict[str, Exposure]


@dataclass(frozen=True)
class Account:
    portfolio_id: str
    benchmark: Exposure
    cash: float
    excluded_sector: str | None
    face: Floats
    """The face held of every bond of the universe."""


def prepare_run(data: Data, params: Params) -> RunInputs:
    return RunInputs(bonds=Bonds.of(data.taxable_universe), benchmarks=benchmark_exposures(data.benchmarks, data.benchmark_sectors))


def prepare_portfolio(data: Data, inputs: RunInputs, params: Params) -> Account:
    row = only(data.portfolios)
    if row.text("benchmark_id") not in inputs.benchmarks:
        msg = f"its benchmark, {row.text('benchmark_id')}, is not in the data"
        raise trellis.Reject(msg)
    return Account(
        portfolio_id=str(data.portfolio_id),
        benchmark=inputs.benchmarks[row.text("benchmark_id")],
        cash=row.number("cash_usd"),
        excluded_sector=row.text_or_none("excluded_sector"),
        face=inputs.bonds.held(data.cash_holdings),
    )


def _eligible(account: Account, bonds: Bonds, params: Params) -> Flags:
    """What the account may buy: coupon governments, agencies, and corporates of good standing and rating."""
    return (
        np.isin(bonds.sleeve, ["Treasury", "Agency", "IG"])
        & (bonds.sector != "STRIPS")
        & (bonds.status == "Clear")
        & (bonds.score <= SCORE[params.min_rating])
        & (bonds.sector != (account.excluded_sector or ""))
    )


def solve(portfolio: Account, inputs: RunInputs, params: Params) -> Results:
    bonds = inputs.bonds
    total = portfolio.cash + float(portfolio.face @ bonds.full_price)
    limits = Limits(
        benchmark=portfolio.benchmark,
        total=total / MILLION,
        krd_penalty=params.krd_penalty_bps / 1e4,
        duration_band=params.duration_band,
        max_dts_ratio=params.max_dts_ratio,
        issuer_cap=params.max_issuer_pct,
        sector_band=params.sector_band_pct,
    )
    if params.min_lot_usd * float(bonds.full_price.min()) > portfolio.cash:
        return Results(reasons=[f"its cash of ${portfolio.cash:,.0f} does not buy one lot of ${params.min_lot_usd:,}"])
    chosen = _choose(portfolio, bonds, params, limits)
    if chosen is None or not chosen.bought.any():
        now = limits.measured(bonds, portfolio.face, Exposure.of(bonds, portfolio.face, total), total)
        broken = RULES.reasons([RULES.check(*found) for found in now])
        return Results(reasons=[f"no purchase brings it nearer its limits: {why}" for why in broken] or ["no purchase of whole lots fits its cash"])
    return _decision(portfolio, bonds, params, limits, chosen=chosen, total=total)


def _choose(account: Account, bonds: Bonds, params: Params, limits: Limits) -> Trades | None:
    value = bonds.full_price * LOT / MILLION
    cash = account.cash / MILLION
    paid = bonds.full_price + bonds.half_spread * bonds.price / 100.0
    most = np.minimum(np.floor(account.cash / (paid * LOT)), bonds.inventory // LOT) * _eligible(account, bonds, params)
    program = TradeProgram(
        value=value,
        held=np.round(account.face / LOT).astype(np.int64),
        most_buy=most,
        buy_cost=value * (bonds.half_spread - bonds.expected_return),
        sell_cost=np.zeros(len(value)),
        sellable=np.zeros(len(value), dtype=bool),
        least_buy=params.min_lot_usd / LOT,
    )
    program.at_most(program.buying(paid / bonds.full_price), cash)
    limits.apply(program, bonds)
    return program.trades()


def _decision(account: Account, bonds: Bonds, params: Params, limits: Limits, *, chosen: Trades, total: float) -> Results:
    face = chosen.bought * LOT
    worth = face * bonds.full_price
    cost = float(face * bonds.price / 100.0 @ bonds.half_spread)
    spent = float(worth.sum()) + cost
    before, after = Exposure.of(bonds, account.face, total), Exposure.of(bonds, account.face + face, total)
    proposals, place = trade_frame(account.portfolio_id, bonds, chosen, LOT)
    proposals = proposals.assign(expected_return=bonds.expected_return[place], roll_down=bonds.roll[place], weight=worth[place] / total)
    wrong = (bonds.sector[place] == account.excluded_sector) | (bonds.status[place] != "Clear")
    checks = [
        RULES.check("invested", spent / account.cash, params.min_invested_pct),
        *(RULES.check(*found) for found in limits.measured(bonds, account.face + face, after, total)),
        RULES.check("exclusions", float(wrong.sum()), 0.0),
        RULES.check("min_lot", float(face[place].min()), float(params.min_lot_usd)),
    ]
    mix = worth / worth.sum()
    metrics = Metrics(
        account_usd=total,
        invested_usd=spent,
        cash_left_usd=account.cash - spent,
        purchase_yield=float(mix @ bonds.ytm),
        purchase_oas=float(mix @ bonds.oas),
        purchase_roll_down=float(mix @ bonds.roll),
        expected_return=float(mix @ bonds.expected_return) - cost / spent,
        cost_usd=cost,
        tracking_error=after.tracking_error(account.benchmark),
        tracking_error_before=before.tracking_error(account.benchmark),
        duration=after.duration,
        duration_gap=after.duration - account.benchmark.duration,
        dts_ratio=after.dts / max(account.benchmark.dts, 1e-9),
        positions_bought=float(len(place)),
    )
    return Results(
        proposals=proposals,
        krd_profile=krd_profile(account.benchmark.krd, before.krd, after.krd),
        sector_allocation=sector_weights(account.benchmark, before, after),
        compliance=RULES.table(checks),
        metrics=metrics,
        reasons=RULES.reasons(checks),
    )


def describe_views() -> ViewSpec:
    """The model's workspace, as data."""
    return views.view_spec(Params)
