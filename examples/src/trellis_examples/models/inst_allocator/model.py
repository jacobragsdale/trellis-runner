"""Allocates scarce dealer offers across institutional accounts, in waves.

Dealers show a few blocks of each bond, and several accounts want the same ones. The run's plan puts the accounts in
waves by priority. An account alone in its wave buys what it wants of what is left. Accounts that share a wave are solved
together: each says what it would buy with the offers to itself, a bond they ask too much of is split in proportion to
those asks, and each is solved again within its share. What every wave takes comes off the inventory the next one sees.

Within that, each account sells what serves it least and buys toward its benchmark's key-rate durations and credit risk
for the most yield and roll-down, net of cost."""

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

from trellis_examples.compliance import Check
from trellis_examples.datasets import trades
from trellis_examples.datasets.benchmarks import BENCHMARK_SECTORS, BENCHMARKS
from trellis_examples.datasets.taxables import TAXABLE_UNIVERSE
from trellis_examples.mandate import BREACH, MARGIN, Limits
from trellis_examples.meta import owned
from trellis_examples.models.inst_allocator import views
from trellis_examples.models.inst_allocator.analysis import build_analysis_datasets
from trellis_examples.models.inst_allocator.tables import HOLDINGS, OFFERS, PORTFOLIOS, RULES, AllocationTrade, InventoryFill, Metrics
from trellis_examples.quant.trading import TradeProgram, Trades
from trellis_examples.rows import only
from trellis_examples.taxable import MILLION, Bonds, Exposure, Floats, KrdPoint, SectorWeight, benchmark_exposures, krd_profile, sector_weights, trade_frame
from trellis_worker.analysis import Resource, SavedRun

__all__ = [
    "Data",
    "GroupMetrics",
    "Inventory",
    "Meta",
    "Metrics",
    "Outputs",
    "Params",
    "Results",
    "build_analysis_datasets",
    "describe_state",
    "describe_views",
    "initial_state",
    "next_state",
    "plan",
    "prepare_portfolio",
    "prepare_run",
    "solve",
    "solve_group",
]

LOT = 100_000.0

type Lots = NDArray[np.int64]


class Params(trellis.Params):
    allocation_policy: Literal["waves", "sequential", "pooled"] = "waves"
    """Who shares. `waves` solves accounts of equal priority together; `sequential` lets every account buy alone, one after
    another; `pooled` puts all of them in one wave, pro rata."""
    line_up: Literal["assigned", "rotating", "reversed"] = "assigned"
    """Who goes first: the assigned priorities, those priorities rotated a place each day so no account is always last, or
    the reverse order."""
    offer_share: Annotated[float, Field(gt=0, le=1)] = 1.0
    """The share of each dealer offer these accounts can count on."""
    krd_penalty_bps: Annotated[float, Field(ge=0, le=200)] = 25.0
    """The yearly return given up to close a year of gap to the benchmark at one key rate."""
    dts_penalty_bps: Annotated[float, Field(ge=0, le=100)] = 6.0
    """The yearly return given up to close a gap of 100 basis-point-years to the benchmark's credit risk."""
    duration_band: Annotated[float, Field(gt=0, le=3)] = 0.3
    """How far an account's duration may be from its benchmark's, in years."""
    max_dts_ratio: Annotated[float, Field(ge=0.5, le=3)] = 1.3
    """The most credit risk, duration times spread, as a multiple of the benchmark's."""
    min_dts_ratio: Annotated[float, Field(ge=0, le=1)] = 0.8
    """The least credit risk, as a multiple of the benchmark's."""
    max_issuer_pct: Annotated[float, Field(gt=0, le=0.5)] = 0.05
    """The most of an account in one corporate issuer."""
    sector_band_pct: Annotated[float, Field(ge=0, le=0.5)] = 0.06
    """How far a corporate sector may be over its benchmark weight."""
    max_turnover_pct: Annotated[float, Field(gt=0, le=1)] = 0.12
    """The most of an account that may be sold."""
    max_cash_pct: Annotated[float, Field(ge=0.001, le=0.2)] = 0.01
    """The most of an account left in cash."""
    min_piece_usd: Annotated[int, Field(ge=100_000, le=25_000_000)] = 1_000_000
    """The smallest trade, and the smallest position a sale may leave, in face."""


class Data(trellis.Datasets):
    portfolios = PORTFOLIOS
    inst_holdings = HOLDINGS
    dealer_offers = OFFERS
    taxable_universe = TAXABLE_UNIVERSE
    benchmarks = BENCHMARKS
    benchmark_sectors = BENCHMARK_SECTORS


class Results(trellis.Results):
    proposals = Table(AllocationTrade, key=("proposal_id",))
    inventory_fills = Table(InventoryFill, key=("bond_id",))
    krd_profile = Table(KrdPoint, key=("tenor",))
    sector_allocation = Table(SectorWeight, key=("sector",))
    compliance = Table(Check, key=("rule_id",))


class GroupMetrics(trellis.Metrics):
    accounts: float
    asked_usd: float
    """What the wave's accounts would buy, each with the offers to itself."""
    bought_usd: float
    fill_ratio: float
    contested_offers: float
    """The offers the wave asked more of than there was, and split."""


class Outputs(trellis.Outputs):
    orders = Output(trades.orders, to="order_staging")


Meta = owned("Allocates scarce dealer offers across institutional accounts in priority waves, tracking each one's benchmark")


@dataclass(frozen=True)
class RunInputs:
    bonds: Bonds
    benchmarks: dict[str, Exposure]
    offered: tuple[int, ...]
    """The lots offered of every bond of the universe: none, for a bond no dealer shows."""
    concession: Floats
    waves: dict[str, int]
    """The wave each account buys in, counting from 1."""


@dataclass(frozen=True)
class Account:
    portfolio_id: str
    benchmark: Exposure
    cash: float
    max_high_yield: float
    face: Floats


@dataclass(frozen=True)
class Inventory:
    """The lots dealers still offer of every bond of the universe. A wave's fills make a new one."""

    left: tuple[int, ...]


# the run


def prepare_run(data: Data, params: Params) -> RunInputs:
    bonds = Bonds.of(data.taxable_universe)
    place = bonds.places(data.dealer_offers["bond_id"])
    offered = np.zeros(len(bonds.ids), dtype=np.int64)
    offered[place] = np.floor(data.dealer_offers["offered_usd"].to_numpy(dtype=np.float64) * params.offer_share / LOT)
    concession = np.zeros(len(bonds.ids))
    concession[place] = data.dealer_offers["concession_bps"].to_numpy(dtype=np.float64)
    return RunInputs(
        bonds=bonds,
        benchmarks=benchmark_exposures(data.benchmarks, data.benchmark_sectors),
        offered=tuple(int(lots) for lots in offered),
        concession=concession,
        waves=_waves(data, params),
    )


def _waves(data: Data, params: Params) -> dict[str, int]:
    line = data.portfolios.sort_values(["priority", "portfolio_id"])
    ids = line["portfolio_id"].astype(str).tolist()
    if params.allocation_policy == "pooled":
        return dict.fromkeys(ids, 1)
    steps = [[portfolio] for portfolio in ids]
    if params.allocation_policy == "waves":
        steps = [members["portfolio_id"].astype(str).tolist() for _, members in line.groupby("priority", sort=True)]
    if params.line_up == "reversed":
        steps = steps[::-1]
    elif params.line_up == "rotating" and steps:
        if data.as_of_date is None:
            msg = "a rotating line-up needs the run's as-of date"
            raise ValueError(msg)
        first = data.as_of_date.toordinal() % len(steps)
        steps = steps[first:] + steps[:first]
    return {portfolio: wave for wave, members in enumerate(steps, 1) for portfolio in members}


def plan(data: Data, inputs: RunInputs, params: Params) -> trellis.Plan:
    waves: dict[int, list[str]] = {}
    for portfolio in sorted(data.portfolio_ids or [], key=lambda one: (inputs.waves[one], one)):
        waves.setdefault(inputs.waves[portfolio], []).append(portfolio)
    return trellis.Plan.waves([members if len(members) == 1 else {f"wave-{wave}": members} for wave, members in sorted(waves.items())])


def initial_state(inputs: RunInputs, params: Params) -> Inventory:
    return Inventory(inputs.offered)


def next_state(results: Results, inputs: RunInputs, params: Params, *, state: Inventory, portfolio_id: str) -> Inventory:
    """The inventory less what an accepted account takes."""
    bought = results.proposals[results.proposals["side"].astype(str) == "Buy"]
    taken = np.round(inputs.bonds.held(bought) / LOT).astype(np.int64)
    left = np.array(state.left, dtype=np.int64) - taken
    if (left < 0).any():
        over = inputs.bonds.ids[left < 0].tolist()
        msg = f"{portfolio_id} takes more of {over} than dealers have left"
        raise ValueError(msg)
    return Inventory(tuple(int(lots) for lots in left))


def prepare_portfolio(data: Data, inputs: RunInputs, params: Params) -> Account:
    row = only(data.portfolios)
    if row.text("benchmark_id") not in inputs.benchmarks:
        msg = f"its benchmark, {row.text('benchmark_id')}, is not in the data"
        raise trellis.Reject(msg)
    return Account(
        portfolio_id=str(data.portfolio_id),
        benchmark=inputs.benchmarks[row.text("benchmark_id")],
        cash=row.number("cash_usd"),
        max_high_yield=row.number("max_high_yield"),
        face=inputs.bonds.held(data.inst_holdings),
    )


# a wave of one account, and a wave of several


def solve(portfolio: Account, inputs: RunInputs, params: Params, *, state: Inventory) -> Results:
    left = np.array(state.left, dtype=np.int64)
    chosen = wanted = _choose(portfolio, inputs, params, np.array(inputs.offered, dtype=np.int64))
    if wanted is None or (wanted.bought > left).any():
        chosen = _choose(portfolio, inputs, params, left)
    if chosen is None or not (chosen.bought.any() or chosen.sold.any()):
        return Results(reasons=["no trade in what dealers have left improves it"])
    asked = np.zeros_like(left) if wanted is None else wanted.bought
    decision = _decision(portfolio, inputs, params, chosen, asked=asked, before=left)
    _leave(decision, inputs, left if decision.reasons else left - chosen.bought)
    return decision


def solve_group(group: trellis.Group[Data, Account], inputs: RunInputs, params: Params, *, state: Inventory) -> trellis.Decisions:
    left = np.array(state.left, dtype=np.int64)
    accounts = [group.portfolios[portfolio] for portfolio in group.portfolio_ids]
    wanted = [_choose(account, inputs, params, np.array(inputs.offered, dtype=np.int64)) for account in accounts]
    asked = np.array([np.zeros_like(left) if choice is None else choice.bought for choice in wanted])
    contested = asked.sum(axis=0) > left
    shares = share_out(asked, left)
    # an account that asked for nothing contested already has its answer
    final = [
        choice if choice is None or not asks[contested].any() else _choose(account, inputs, params, shares[number])
        for number, (account, choice, asks) in enumerate(zip(accounts, wanted, asked, strict=True))
    ]
    decisions: dict[str, Results] = {}
    for account, choice, asks in zip(accounts, final, asked, strict=True):
        if choice is None or not (choice.bought.any() or choice.sold.any()):
            decisions[account.portfolio_id] = Results(reasons=["no trade in its share of the offers improves it"])
        else:
            decisions[account.portfolio_id] = _decision(account, inputs, params, choice, asked=asks, before=left)
    price = inputs.bonds.full_price * LOT
    # a rejected account takes nothing, so what it chose is still there for the next wave
    got = np.array([np.zeros_like(left) if choice is None or decisions[account.portfolio_id].reasons else choice.bought for account, choice in zip(accounts, final, strict=True)])
    taken = got.sum(axis=0)
    for decision in decisions.values():
        _leave(decision, inputs, left - taken)
    metrics = GroupMetrics(
        accounts=float(len(accounts)),
        asked_usd=float(asked.sum(axis=0) @ price),
        bought_usd=float(taken @ price),
        fill_ratio=filled(asked, got, price),
        contested_offers=float(contested.sum()),
    )
    return trellis.Decisions(decisions, metrics=metrics)


def _leave(decision: Results, inputs: RunInputs, after: Lots) -> None:
    """Writes what the account's wave leaves of each offer into its fills, once every account of the wave is decided."""
    fills = decision.tables["inventory_fills"]
    if len(fills):
        decision.tables["inventory_fills"] = fills.assign(after_usd=after[np.array(inputs.offered) > 0] * LOT)


def filled(asked: Lots, got: Lots, price: Floats) -> float:
    """The share of what was asked for that was got, by value. A bond bought in place of another does not count."""
    wants = float((asked * price).sum())
    return float((np.minimum(asked, got) * price).sum()) / wants if wants > 0 else 1.0


def share_out(asked: Lots, left: Lots) -> Lots:
    """The most lots each account may take of each bond: a row per account, and a column per bond.

    A bond asked too much of is split in proportion to the asks, in whole lots, the odd ones going to the largest
    fractions. Of any other, an account may have all it asked for and an equal part of the rest. No column adds up to more
    than is left."""
    total = asked.sum(axis=0)
    contested = total > left
    exact = asked * np.where(contested, left / np.maximum(total, 1), 1.0)
    shares = np.floor(exact + 1e-9).astype(np.int64)
    odd = np.where(contested, left - shares.sum(axis=0), 0)
    rank = np.argsort(np.argsort(shares - exact, axis=0, kind="stable"), axis=0, kind="stable")
    shares += rank < odd
    return shares + np.where(contested, 0, (left - total) // len(asked))


def _limits(account: Account, bonds: Bonds, params: Params) -> Limits:
    return Limits(
        benchmark=account.benchmark,
        total=(account.cash + float(account.face @ bonds.full_price)) / MILLION,
        krd_penalty=params.krd_penalty_bps / 1e4,
        duration_band=params.duration_band,
        max_dts_ratio=params.max_dts_ratio,
        issuer_cap=params.max_issuer_pct,
        sector_band=params.sector_band_pct,
        dts_penalty=params.dts_penalty_bps / 1e4,
    )


def _choose(account: Account, inputs: RunInputs, params: Params, available: Lots) -> Trades | None:
    bonds, limits = inputs.bonds, _limits(account, inputs.bonds, params)
    value = bonds.full_price * LOT / MILLION
    dirty = bonds.price / 100.0 / bonds.full_price
    sell_spread, buy_spread = bonds.half_spread * dirty, (bonds.half_spread - inputs.concession) * dirty
    allowed = bonds.status == "Clear"
    allowed &= (bonds.sleeve != "HY") | (account.max_high_yield > 0)
    allowed &= (bonds.sleeve != "MBS") | (account.benchmark.sectors["Agency MBS"] > 0)
    piece = math.ceil(params.min_piece_usd / LOT)
    program = TradeProgram(
        value=value,
        held=np.round(account.face / LOT).astype(np.int64),
        most_buy=np.minimum(available, np.floor(params.max_turnover_pct * limits.total * 2.0 / value)) * allowed,
        buy_cost=value * (buy_spread - bonds.expected_return),
        sell_cost=value * (sell_spread + bonds.expected_return),
        sellable=np.ones(len(value), dtype=bool),
        least_buy=piece,
        least_sell=piece,
        least_left=piece,
    )
    cash = account.cash / MILLION
    spend = [*program.buying(1.0 + buy_spread), *program.selling(-(1.0 - sell_spread))]
    program.at_most(spend, cash)
    program.under([(block, -np.asarray(amount)) for block, amount in spend], (params.max_cash_pct - MARGIN) * limits.total - cash, BREACH)
    program.at_most(program.selling(np.ones(len(value))), params.max_turnover_pct * limits.total)
    limits.apply(program, bonds)
    program.keep(bonds.dts / 100.0, low=(params.min_dts_ratio + MARGIN) * account.benchmark.dts * limits.total / 100.0, penalty=BREACH)
    program.keep((bonds.sleeve == "HY").astype(np.float64), high=max(account.max_high_yield - MARGIN, 0.0) * limits.total, penalty=BREACH)
    return program.trades(gap=3e-3, nodes=40, shortlist=8)


def _decision(account: Account, inputs: RunInputs, params: Params, chosen: Trades, *, asked: Lots, before: Lots) -> Results:
    bonds, limits, benchmark = inputs.bonds, _limits(account, inputs.bonds, params), account.benchmark
    total = limits.total * MILLION
    face = account.face + (chosen.bought - chosen.sold) * LOT
    paid = bonds.half_spread - inputs.concession
    cost = float((chosen.bought * paid + chosen.sold * bonds.half_spread) @ bonds.price) * LOT / 100.0
    bought, sold = (float(lots @ bonds.full_price) * LOT for lots in (chosen.bought, chosen.sold))
    cash = account.cash + sold - bought - cost
    was, now = Exposure.of(bonds, account.face, total), Exposure.of(bonds, face, total)
    shift = (face - account.face) * bonds.full_price / total
    return_before = float(account.face * bonds.full_price / total @ bonds.expected_return)
    gain = float(shift @ bonds.expected_return)
    of_offer = float(np.divide(chosen.bought, before, out=np.zeros(len(before)), where=before > 0).max())
    checks = [
        *(RULES.check(*found) for found in limits.measured(bonds, face, now, total)),
        RULES.check("dts_floor", now.dts / max(benchmark.dts, 1e-9), params.min_dts_ratio),
        RULES.check("high_yield", float((face * bonds.full_price)[bonds.sleeve == "HY"].sum()) / total, account.max_high_yield),
        RULES.check("turnover", sold / total, params.max_turnover_pct),
        RULES.check("cash", cash / total, params.max_cash_pct),
        RULES.check("inventory", of_offer, 1.0),
    ]
    wave = inputs.waves[account.portfolio_id]
    proposals, place = trade_frame(account.portfolio_id, bonds, chosen, LOT, buy_spread=paid)
    buys = (proposals["side"] == "Buy").to_numpy()
    proposals = proposals.assign(expected_return=bonds.expected_return[place], concession_bps=np.where(buys, inputs.concession[place], 0.0), weight_change=shift[place], wave=wave)
    offers = np.flatnonzero(np.array(inputs.offered) > 0)
    fills = pd.DataFrame(
        {
            "bond_id": bonds.ids[offers],
            "wave": wave,
            "before_usd": before[offers] * LOT,
            "asked_usd": asked[offers] * LOT,
            "taken_usd": chosen.bought[offers] * LOT,
            "after_usd": before[offers] * LOT,  # until every account of the wave is decided
        }
    )
    wants = float(asked @ bonds.full_price) * LOT
    metrics = Metrics(
        account_usd=total,
        wave=float(wave),
        asked_usd=wants,
        bought_usd=bought,
        sold_usd=sold,
        turnover_pct=sold / total,
        fill_ratio=filled(asked, chosen.bought, bonds.full_price),
        return_before=return_before,
        return_after=return_before + gain,
        net_gain_bps=gain - cost / total,
        cost_usd=cost,
        tracking_error_before=was.tracking_error(benchmark),
        tracking_error=now.tracking_error(benchmark),
        dts_ratio_before=was.dts / max(benchmark.dts, 1e-9),
        dts_ratio=now.dts / max(benchmark.dts, 1e-9),
        duration_gap=now.duration - benchmark.duration,
    )
    return Results(
        proposals=proposals,
        inventory_fills=fills,
        krd_profile=krd_profile(benchmark.krd, was.krd, now.krd),
        sector_allocation=sector_weights(benchmark, was, now),
        compliance=RULES.table(checks),
        metrics=metrics,
        reasons=RULES.reasons(checks),
    )


def describe_views() -> ViewSpec:
    """The model's workspace, as data."""
    return views.view_spec(Params)


def describe_state(run: SavedRun, state: Inventory) -> tuple[Resource, ...]:
    """The face dealers still show of each bond they offered, for a page to list by name."""
    universe = run.inputs["taxable_universe"]
    issuers = dict(zip(universe["bond_id"].astype(str), universe["issuer_name"].astype(str), strict=True))
    offered = set(run.inputs["dealer_offers"]["bond_id"].astype(str))
    left = zip(Bonds.of(universe).ids.tolist(), state.left, strict=True)
    return tuple(Resource(bond, issuers[bond], lots * LOT, "USD face") for bond, lots in left if bond in offered)
