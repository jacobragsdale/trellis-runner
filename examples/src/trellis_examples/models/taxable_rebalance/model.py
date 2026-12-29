"""Rebalances a taxable account that has drifted from its benchmark: sells what has rolled to the flat part of the curve
or pays too little for its risk, and buys what earns more, net of what both trades cost.

It weighs two aims at once. One is return: a year's yield and roll-down, less expected credit loss, less the spread. The
other is fit: the gap to the benchmark at each key rate, inside bands on duration, credit risk, sectors and issuers. A
turnover cap decides how much of either the account can afford."""

import math
from dataclasses import dataclass
from typing import Annotated

import numpy as np
import pandas as pd
import trellis
from fi_core.views import ViewSpec
from pydantic import Field
from trellis import Output, Table

from trellis_examples.compliance import Check, told_apart
from trellis_examples.datasets import trades
from trellis_examples.datasets.benchmarks import BENCHMARK_SECTORS, BENCHMARKS
from trellis_examples.datasets.taxables import TAXABLE_UNIVERSE
from trellis_examples.mandate import BREACH, MARGIN, Limits
from trellis_examples.meta import owned
from trellis_examples.models.taxable_rebalance import views
from trellis_examples.models.taxable_rebalance.analysis import build_analysis_datasets
from trellis_examples.models.taxable_rebalance.tables import HOLDINGS, PORTFOLIOS, RULES, Metrics, PositionAfter, RebalanceTrade
from trellis_examples.quant.trading import TradeProgram, Trades
from trellis_examples.rows import only
from trellis_examples.taxable import MILLION, Bonds, Exposure, Floats, KrdPoint, SectorWeight, benchmark_exposures, krd_profile, sector_weights, trade_frame

__all__ = ["Data", "Meta", "Metrics", "Outputs", "Params", "Results", "build_analysis_datasets", "describe_views", "prepare_portfolio", "prepare_run", "solve"]

LOT = 5_000.0


class Params(trellis.Params):
    max_turnover_pct: Annotated[float, Field(gt=0, le=1)] = 0.20
    """The most of the account that may be sold."""
    krd_penalty_bps: Annotated[float, Field(ge=0, le=200)] = 20.0
    """The yearly return given up to close a year of gap to the benchmark at one key rate."""
    duration_band: Annotated[float, Field(gt=0, le=3)] = 0.25
    """How far the account's duration may be from its benchmark's, in years."""
    max_dts_ratio: Annotated[float, Field(ge=0.5, le=3)] = 1.5
    """The most credit risk, duration times spread, as a multiple of the benchmark's."""
    min_dts_ratio: Annotated[float, Field(ge=0, le=1)] = 0.7
    """The least credit risk, as a multiple of the benchmark's."""
    max_issuer_pct: Annotated[float, Field(gt=0, le=0.5)] = 0.06
    """The most of the account in one corporate issuer."""
    sector_band_pct: Annotated[float, Field(ge=0, le=0.5)] = 0.06
    """How far a corporate sector may be over its benchmark weight."""
    cost_weight: Annotated[float, Field(ge=0, le=5)] = 1.0
    """How much a dollar of trading cost weighs against a dollar of the first year's return. Under 1 spreads the cost over
    a longer holding period."""
    min_trade_usd: Annotated[int, Field(ge=5_000, le=1_000_000)] = 50_000
    """The smallest trade, and the smallest position a sale may leave, in face."""
    max_cash_pct: Annotated[float, Field(ge=0.001, le=0.2)] = 0.01
    """The most of the account left in cash."""
    min_improvement_bps: Annotated[float, Field(ge=-100, le=200)] = 0.0
    """The least the rebalance must add, in basis points of the account: the return gained and the curve gap closed, net
    of cost. One that adds less is rejected, and the account left as it is."""


class Data(trellis.Datasets):
    portfolios = PORTFOLIOS
    rebalance_holdings = HOLDINGS
    taxable_universe = TAXABLE_UNIVERSE
    benchmarks = BENCHMARKS
    benchmark_sectors = BENCHMARK_SECTORS


class Results(trellis.Results):
    proposals = Table(RebalanceTrade, key=("proposal_id",))
    positions_after = Table(PositionAfter, key=("bond_id",))
    krd_profile = Table(KrdPoint, key=("tenor",))
    sector_allocation = Table(SectorWeight, key=("sector",))
    compliance = Table(Check, key=("rule_id",))


class Outputs(trellis.Outputs):
    orders = Output(trades.orders, to="order_staging")


Meta = owned("Rebalances a taxable account toward its benchmark's curve and credit risk, for more yield and roll-down net of cost")


@dataclass(frozen=True)
class RunInputs:
    bonds: Bonds
    benchmarks: dict[str, Exposure]


@dataclass(frozen=True)
class Account:
    portfolio_id: str
    benchmark: Exposure
    cash: float
    face: Floats


def prepare_run(data: Data, params: Params) -> RunInputs:
    return RunInputs(bonds=Bonds.of(data.taxable_universe), benchmarks=benchmark_exposures(data.benchmarks, data.benchmark_sectors))


def prepare_portfolio(data: Data, inputs: RunInputs, params: Params) -> Account:
    row = only(data.portfolios)
    if row.text("benchmark_id") not in inputs.benchmarks:
        msg = f"its benchmark, {row.text('benchmark_id')}, is not in the data"
        raise trellis.Reject(msg)
    if data.rebalance_holdings.empty:
        msg = "it holds nothing to rebalance"
        raise trellis.Reject(msg)
    return Account(
        portfolio_id=str(data.portfolio_id), benchmark=inputs.benchmarks[row.text("benchmark_id")], cash=row.number("cash_usd"), face=inputs.bonds.held(data.rebalance_holdings)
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
    chosen = _choose(portfolio, bonds, params, limits)
    if chosen is None or not (chosen.bought.any() or chosen.sold.any()):
        return Results(reasons=["no trade improves it: it is inside its limits, and nothing earns more than it costs to buy"])
    return _decision(portfolio, bonds, params, limits, chosen=chosen, total=total)


def _choose(account: Account, bonds: Bonds, params: Params, limits: Limits) -> Trades | None:
    value = bonds.full_price * LOT / MILLION
    held = np.round(account.face / LOT).astype(np.int64)
    spread = bonds.half_spread * bonds.price / 100.0 / bonds.full_price
    allowed = (bonds.status == "Clear") & (bonds.sector != "STRIPS") & np.isin(bonds.sleeve, ["Treasury", "Agency", "MBS", "IG"])
    # nothing outside the benchmark's own kind: an account measured against governments and credit buys no mortgages
    allowed &= np.array([account.benchmark.sectors[sector] > 0 for sector in bonds.sector]) | (bonds.sleeve == "IG")
    least = math.ceil(params.min_trade_usd / LOT)
    program = TradeProgram(
        value=value,
        held=held,
        most_buy=np.minimum(np.floor(params.max_turnover_pct * limits.total * 1.5 / value), bonds.inventory // LOT) * allowed,
        buy_cost=value * (params.cost_weight * spread - bonds.expected_return),
        sell_cost=value * (params.cost_weight * spread + bonds.expected_return),
        sellable=np.ones(len(value), dtype=bool),
        least_buy=least,
        least_sell=least,
        least_left=least,
    )
    cash = account.cash / MILLION
    spend = [*program.buying(1.0 + spread), *program.selling(-(1.0 - spread))]
    program.at_most(spend, cash)
    program.under([(block, -np.asarray(amount)) for block, amount in spend], (params.max_cash_pct - MARGIN) * limits.total - cash, BREACH)
    program.at_most(program.selling(np.ones(len(value))), params.max_turnover_pct * limits.total)
    limits.apply(program, bonds)
    program.keep(bonds.dts / 100.0, low=(params.min_dts_ratio + MARGIN) * account.benchmark.dts * limits.total / 100.0, penalty=BREACH)
    return program.trades(gap=2e-3, nodes=40, shortlist=8)


def _decision(account: Account, bonds: Bonds, params: Params, limits: Limits, *, chosen: Trades, total: float) -> Results:
    change = (chosen.bought - chosen.sold) * LOT
    face = account.face + change
    traded = np.abs(change)
    cost = float(traded * bonds.price / 100.0 @ bonds.half_spread)
    cash = account.cash - float(change @ bonds.full_price) - cost
    sold = float(chosen.sold * LOT @ bonds.full_price)
    before, after = Exposure.of(bonds, account.face, total), Exposure.of(bonds, face, total)
    weights_before, weights_after = account.face * bonds.full_price / total, face * bonds.full_price / total
    shift = weights_after - weights_before
    return_before = float(weights_before @ bonds.expected_return)
    return_after = float(weights_after @ bonds.expected_return)
    gaps_closed = float(np.abs(before.krd - account.benchmark.krd).sum() - np.abs(after.krd - account.benchmark.krd).sum())
    net_gain = return_after - return_before - cost / total
    improvement = net_gain + gaps_closed * params.krd_penalty_bps / 1e4
    left = face[(chosen.sold > 0) & (face > 0)]
    # clearing a position smaller than a round lot is the one small trade allowed
    cleared = (chosen.sold > 0) & (face <= 0)
    kept = traded[(traded > 0) & ~cleared]
    smallest = float(min(kept.min() if len(kept) else params.min_trade_usd, left.min() if len(left) else math.inf))
    was_inside = all(actual <= limit for _, actual, limit in limits.measured(bonds, account.face, before, total))
    least = params.min_improvement_bps / 1e4
    if not was_inside:
        # an account already outside a limit is brought back whatever it costs
        least = min(least, improvement)
    checks = [
        *(RULES.check(*found) for found in limits.measured(bonds, face, after, total)),
        RULES.check("dts_floor", after.dts / max(account.benchmark.dts, 1e-9), params.min_dts_ratio),
        RULES.check("turnover", sold / total, params.max_turnover_pct),
        RULES.check("cash", cash / total, params.max_cash_pct),
        RULES.check("worth_it", improvement, least),
        RULES.check("no_dust", smallest, float(params.min_trade_usd)),
    ]
    proposals, place = trade_frame(account.portfolio_id, bonds, chosen, LOT)
    proposals = proposals.assign(expected_return=bonds.expected_return[place], roll_down=bonds.roll[place], weight_change=shift[place])
    metrics = Metrics(
        account_usd=total,
        return_before=return_before,
        return_after=return_after,
        yield_change=float(shift @ bonds.ytm),
        roll_change=float(shift @ bonds.roll),
        loss_change=float(shift @ bonds.loss),
        cost_bps=cost / total,
        cost_usd=cost,
        net_gain_bps=net_gain,
        improvement_bps=improvement,
        turnover_pct=sold / total,
        tracking_error_before=before.tracking_error(account.benchmark),
        tracking_error=after.tracking_error(account.benchmark),
        duration_gap=after.duration - account.benchmark.duration,
        dts_ratio_before=before.dts / max(account.benchmark.dts, 1e-9),
        dts_ratio=after.dts / max(account.benchmark.dts, 1e-9),
        trades=float(len(place)),
    )
    reasons = RULES.reasons(check for check in checks if check[0] != "worth_it")
    if "worth_it" in RULES.failed(checks):
        adds, enough = told_apart(improvement, least, "bp")
        reasons.append(f"the rebalance adds {adds} after costs, under the {enough} that makes it worth trading")
    owned_bonds = np.flatnonzero((account.face > 0) | (face > 0))
    return Results(
        proposals=proposals,
        positions_after=pd.DataFrame({"bond_id": bonds.ids[owned_bonds], "before_usd": weights_before[owned_bonds] * total, "after_usd": weights_after[owned_bonds] * total}),
        krd_profile=krd_profile(account.benchmark.krd, before.krd, after.krd),
        sector_allocation=sector_weights(account.benchmark, before, after),
        compliance=RULES.frame(checks),
        metrics=metrics,
        reasons=reasons,
    )


def describe_views() -> ViewSpec:
    """The model's workspace, as data."""
    return views.view_spec(Params)
