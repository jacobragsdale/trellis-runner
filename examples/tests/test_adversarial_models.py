"""Every model under params and data nobody would choose: each param at either end, all of them at once, random mixtures, and
accounts with a cent or a fortune in cash.

A model may turn any of these down. It may not raise, which Trellis would report as one more rejection, nor propose a trade
that its own blotter would refuse. What is promised of a decision is worked out here from the fixture's data, and never
read from the numbers the model reports of itself.
"""

import random
import re
import typing
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest
import trellis
from annotated_types import Ge, Gt, Le
from helpers import MODELS, NOBODY, decide_all, fixture_folder, frames, module, preset, saved_id, solve, spec_of

from trellis_examples.models.inst_allocator.model import Inventory
from trellis_worker import registry
from trellis_worker.results.rollups import is_fault

type Params = dict[str, Any]

TODAY = pd.Timestamp("2026-10-16")
BROKEN = re.compile(r"Error|Traceback|\bnan\b|\binf\b", re.IGNORECASE)


# what is tried


def ends(model_id: str) -> dict[str, tuple[Any, ...]]:
    """Each param's least and most, or its every choice, from the model's own declaration of it."""
    found: dict[str, tuple[Any, ...]] = {}
    for name, field in module(model_id).Params.model_fields.items():
        if field.annotation is bool:
            found[name] = (True, False)
        elif typing.get_origin(field.annotation) is typing.Literal:
            found[name] = typing.get_args(field.annotation)
        else:
            low = next(one.ge if isinstance(one, Ge) else one.gt + 1e-4 for one in field.metadata if isinstance(one, Ge | Gt))
            high = next(one.le for one in field.metadata if isinstance(one, Le))
            found[name] = (int(low), int(high)) if field.annotation is int else (float(low), float(high))
    return found


def one_at_an_end(model_id: str) -> Iterator[Params]:
    for name, values in ends(model_id).items():
        yield from ({name: value} for value in values)


def all_at_an_end(model_id: str) -> Iterator[Params]:
    params = ends(model_id)
    yield {name: values[0] for name, values in params.items()}
    yield {name: values[-1] for name, values in params.items()}
    # the loosest of everything a decision is limited by, which leaves the solver the most to choose from
    yield {name: values[0] if name.startswith("min_") else values[-1] for name, values in params.items() if name.startswith(("min_", "max_", "duration_", "sector_"))}


def mixtures(model_id: str, count: int) -> Iterator[Params]:
    """Random params, an end as often as not, half of the time some of them and half of the time all."""
    chance, params = random.Random(f"mixtures of {model_id}"), ends(model_id)

    def value(values: tuple[Any, ...]) -> object:
        low, high = values[0], values[-1]
        if isinstance(low, str | bool) or chance.random() < 0.5:
            return chance.choice(values)
        # near the low end more often, where the caps bind
        between = low + (high - low) * chance.random() ** 2
        return round(between) if isinstance(low, int) else between

    for number in range(count):
        names = list(params) if number % 2 else chance.sample(list(params), chance.randint(2, len(params) - 1))
        yield {name: value(params[name]) for name in names}


def some(model_id: str, number: int, count: int) -> list[str]:
    """`count` portfolios of the fixture, the next ones for each `number`. The allocator's are decided together."""
    every = [str(one) for one in frames(model_id)["portfolios"]["portfolio_id"]]
    if model_id == "inst_allocator":
        return every
    count *= 10 if model_id == "muni_ladder" else 1
    return [every[(number * count + place) % len(every)] for place in range(min(count, len(every)))]


# what is promised


def check_sound(model_id: str, run: trellis.Run, tried: object) -> None:
    """What every run keeps to, whatever it was asked."""
    blotter = spec_of(model_id).blotter
    faults = [reason for reason in run.reasons["reason"].astype(str) if is_fault(reason) or BROKEN.search(reason)]
    assert not faults, (tried, faults[:3])
    unknown = run.metrics[~np.isfinite(run.metrics["value"].to_numpy(dtype=np.float64))]
    assert unknown.empty, (tried, unknown)
    for name in module(model_id).Results.declared():
        assert not np.isinf(run.all[name].select_dtypes("number").to_numpy(dtype=np.float64)).any(), (tried, name)

    accepted = set(run.status.loc[run.status["status"] == "accepted", "portfolio_id"])
    trades = run.all["proposals"]
    assert accepted <= set(trades["portfolio_id"]), (tried, "an accepted portfolio has something to do")
    assert (trades["face_usd"] > 0).all(), tried
    assert (trades["face_usd"] % blotter.lot_increment_usd == 0).all(), (tried, "an order's face is whole lots")
    assert set(trades["side"].astype(str)) <= set(blotter.allowed_sides), tried
    assert (trades[["limit_price", "net_money_usd"]] > 0).all(axis=None), tried
    assert not trades.duplicated(["portfolio_id", "proposal_id"]).any(), tried

    checks = run.all["compliance"]
    failing = set(checks.loc[checks["status"].astype(str) == "fail", "portfolio_id"])
    assert not failing & accepted, (tried, "an accepted portfolio breaks no hard rule")
    assert set(checks["portfolio_id"]) - accepted <= failing, (tried, "a rule check says why a decision was turned down")


@pytest.mark.parametrize("model_id", MODELS)
def test_no_param_at_either_end_breaks_a_model(model_id: str) -> None:
    for number, params in enumerate(one_at_an_end(model_id)):
        check_sound(model_id, solve(model_id, some(model_id, number, 1), **params), params)


@pytest.mark.parametrize("model_id", MODELS)
def test_no_mixture_of_params_breaks_a_model(model_id: str) -> None:
    for number, params in enumerate([*all_at_an_end(model_id), *mixtures(model_id, 9)]):
        check_sound(model_id, solve(model_id, some(model_id, number, 3), **params), params)


@pytest.mark.slow
@pytest.mark.parametrize("model_id", MODELS)
def test_no_mixture_of_many_breaks_a_model(model_id: str) -> None:
    for number, params in enumerate(mixtures(model_id, 40)):
        check_sound(model_id, solve(model_id, some(model_id, number, 2), **params), params)


@pytest.mark.parametrize("model_id", MODELS)
def test_no_amount_of_money_breaks_a_model(model_id: str) -> None:
    listing = frames(model_id)["portfolios"]
    money = [name for name in ("cash_usd", "withdrawal_usd", "premium_usd", "growth_assets_usd", "short_gains_ytd_usd", "loss_carryforward_usd") if name in listing]
    for number, amount in enumerate((0.01, 999.99, 24_999.50, 123_456.78, 47_777_777.77, 9e9)):
        for name in money:
            ids = some(model_id, number, 2)
            changed = listing[listing["portfolio_id"].isin(ids)].assign(**{name: amount})
            check_sound(model_id, solve(model_id, ids, {"portfolios": changed}), {name: amount})


@pytest.mark.parametrize("model_id", MODELS)
def test_a_run_that_accepts_nobody_has_the_tables_of_one_that_does(model_id: str, analysed: Callable[[str], dict[str, pa.Table]], tmp_path: Path) -> None:
    model = module(model_id)
    run = trellis.run(model, params=model.Params(**NOBODY[model_id]), portfolios=some(model_id, 0, 4), data=fixture_folder(model_id), snapshots=tmp_path, env_file=None, workers=1)
    check_sound(model_id, run, NOBODY[model_id])
    assert not (run.status["status"] == "accepted").any()
    found = registry.extract_analysis_datasets(model_id, trellis.open_run(saved_id(run), snapshots=tmp_path, env_file=None))
    assert {name: table.schema for name, table in found.items()} == {name: table.schema for name, table in analysed(model_id).items()}


def test_no_reason_says_that_a_number_is_under_itself() -> None:
    """A yield of 4.998% was once turned down as `5.00%, under the 5.00% asked for`."""
    compared = 0
    asked: tuple[Params, ...] = ({"min_tey_pct": 0.05}, {"min_tey_pct": 0.046}, {"min_invested_pct": 0.97})
    for params in asked:
        for reason in solve("muni_ladder", some("muni_ladder", 0, 100), **params).reasons["reason"].astype(str):
            numbers = re.findall(r"[\d.]+%", reason)
            assert len(set(numbers)) == len(numbers), reason
            compared += len(numbers) == 2
    assert compared > 100


# municipal


def test_every_bond_a_ladder_buys_clears_the_de_minimis_line_and_the_amt() -> None:
    universe = frames("muni_ladder")["muni_universe"].set_index("bond_id")
    clients = frames("muni_ladder")["portfolios"].set_index("portfolio_id")
    everyone = [str(one) for one in clients.index[:120]]
    bought = 0
    for buffer in (0.0, 0.5, 2.0, 5.0):
        for allow_amt in (True, False):
            run = solve("muni_ladder", everyone, de_minimis_buffer_pts=buffer, allow_amt=allow_amt, max_amt_pct=1.0, min_tey_pct=0.0)
            trades = run.tables["proposals"]
            bonds = universe.reindex(trades["bond_id"].astype(str).tolist())
            assert (trades["limit_price"].to_numpy() >= bonds["de_minimis_price"].to_numpy() + buffer - 1e-9).all()
            private = bonds["amt"].to_numpy(dtype=bool)
            assert not (private & clients["amt_sensitive"].loc[trades["portfolio_id"].astype(str)].to_numpy(dtype=bool)).any()
            assert private.any() == allow_amt, "the fixture has private-activity bonds worth buying"
            bought += len(trades)
    assert bought > 0


def _alike(bonds: pd.DataFrame, one: str, other: str, params: Mapping[str, float]) -> bool:
    """Whether two bonds could be called substantially identical: one bond, or one obligor's with a like coupon or maturity."""
    if one == other:
        return True
    pair = bonds.loc[[one, other]]
    years = abs((pair["maturity_date"].iloc[0] - pair["maturity_date"].iloc[1]).days) / 365.25
    apart = abs(pair["coupon"].iloc[0] - pair["coupon"].iloc[1]) >= params["min_coupon_difference"] and years >= params["min_maturity_difference"]
    return bool(pair["issuer_id"].iloc[0] == pair["issuer_id"].iloc[1] and not apart)


def _ledger(chance: random.Random, lots: pd.DataFrame, bonds: list[str]) -> pd.DataFrame:
    """Trades around the thirtieth day, half of them of bonds the client holds."""
    trades = []
    for portfolio, held in lots.groupby("portfolio_id", observed=True):
        for number in range(6):
            side, bond = chance.choice(("Buy", "Sell")), chance.choice(held["bond_id"].astype(str).tolist() if number % 2 else bonds)
            trades.append(
                {
                    "portfolio_id": portfolio,
                    "trade_id": f"T{number}",
                    "bond_id": bond,
                    "side": side,
                    "trade_date": TODAY - pd.Timedelta(days=chance.choice((0, 1, 29, 30, 31, 45))),
                    "face_usd": 25_000.0,
                    "realized_gain_usd": chance.choice((-750.0, 0.0, 750.0)) if side == "Sell" else 0.0,
                }
            )
    return pd.DataFrame(trades)


def test_no_harvest_is_a_wash_sale_whatever_was_traded_around_the_thirtieth_day() -> None:
    data = frames("muni_tlh")
    bonds, lots = data["muni_universe"].set_index("bond_id"), data["tlh_lots"]
    clients = [str(one) for one in data["portfolios"]["portfolio_id"]]
    chance, pairs = random.Random("wash sales"), 0
    for _ in range(12):
        params = {"min_coupon_difference": chance.choice((0.0, 0.0025, 0.01)), "min_maturity_difference": chance.choice((0.0, 1.5, 5.0))}
        ledger = _ledger(chance, lots, [str(one) for one in bonds.index])
        changed = {"tlh_trades": ledger}
        for client, decision in decide_all("muni_tlh", clients, changed, min_tax_alpha_usd=0.0, **params).items():
            if not decision.accepted:
                continue
            trades, own = decision.proposals, ledger[ledger["portfolio_id"] == client]
            lately = own[own["trade_date"] >= TODAY - pd.Timedelta(days=30)]
            fresh = lots[(lots["portfolio_id"] == client) & (lots["acquired_date"] >= TODAY - pd.Timedelta(days=30))]
            owned_lately = {*lately.loc[lately["side"] == "Buy", "bond_id"], *fresh["bond_id"].astype(str)}
            lost_lately = set(lately.loc[(lately["side"] == "Sell") & (lately["realized_gain_usd"] < 0), "bond_id"])
            sold = {str(one) for one in trades.loc[trades["side"] == "Sell", "bond_id"]}
            bought = {str(one) for one in trades.loc[trades["side"] == "Buy", "bond_id"]}
            assert not [(one, other) for one in sold for other in owned_lately if _alike(bonds, one, other, params)]
            assert not [(one, other) for one in bought for other in sold | lost_lately if _alike(bonds, one, other, params)]
            pairs += len(sold)
    assert pairs > 50, "the ledgers leave something to harvest"


def test_no_lot_is_left_as_dust() -> None:
    lots = frames("muni_liquidity")["withdrawal_lots"].set_index("lot_id")["face_usd"]
    clients = [str(one) for one in frames("muni_liquidity")["portfolios"]["portfolio_id"]]
    chance, parts = random.Random("dust"), 0
    for _ in range(10):
        least = chance.choice((5_000, 10_000, 25_000, 40_000, 100_000))
        run = solve(
            "muni_liquidity",
            clients,
            min_remaining_lot_usd=least,
            min_sale_usd=chance.choice((5_000, 10_000, 30_000)),
            max_overshoot_usd=chance.choice((6_500.0, 7_500.0, 20_000.0)),
            max_cost_pct=0.5,
        )
        trades = run.tables["proposals"]
        left = lots.loc[trades["lot_id"].astype(str)].to_numpy() - trades["face_usd"].to_numpy()
        assert ((left == 0) | (left >= least)).all()
        parts += int((left > 0).sum())
    assert parts > 0, "some lot is sold in part"


# institutional

SHARED: dict[str, Params] = {
    "default": {},
    "pooled": {"allocation_policy": "pooled"},
    "scarce": preset("inst_allocator", "scarce"),
    "pooled, with one turned down": {"allocation_policy": "pooled", "offer_share": 0.3, "duration_band": 0.1},
    "one by one, with some turned down": {"allocation_policy": "sequential", "offer_share": 0.2},
    "an odd share of each offer": {"offer_share": 0.137, "duration_band": 1.0, "min_dts_ratio": 0.0},
    "the last first": {"line_up": "reversed", "offer_share": 0.5},
}


@pytest.mark.parametrize("params", SHARED.values(), ids=SHARED)
def test_dealers_offers_are_never_taken_twice_nor_lost(params: Params, tmp_path: Path) -> None:
    data, model = frames("inst_allocator"), module("inst_allocator")
    run = trellis.run(model, params=model.Params(**params), data=fixture_folder("inst_allocator"), snapshots=tmp_path, env_file=None, workers=1)
    check_sound("inst_allocator", run, params)
    share = float(params.get("offer_share", 1.0))
    offers = data["dealer_offers"].set_index("bond_id")["offered_usd"]
    offered = np.floor(offers * share / 100_000) * 100_000
    offered = offered[offered > 0]
    purchases = run.tables["proposals"].query("side == 'Buy'")
    taken = purchases.groupby("bond_id")["face_usd"].sum()
    assert (taken <= offers[taken.index] * share).all()

    # what each wave finds is what the accepted accounts before it left, and so is the state it was handed
    everyone = run.all["inventory_fills"]
    waves = everyone.groupby("portfolio_id")["wave"].first()
    assert set(waves.index) == set(data["portfolios"]["portfolio_id"])
    bonds = sorted(data["taxable_universe"]["bond_id"].astype(str))
    for portfolio, wave in waves.items():
        earlier = purchases[purchases["portfolio_id"].map(waves) < wave].groupby("bond_id")["face_usd"].sum()
        same = purchases[purchases["portfolio_id"].map(waves) == wave].groupby("bond_id")["face_usd"].sum()
        found = offered - earlier.reindex(offered.index, fill_value=0.0)
        rows = everyone[everyone["portfolio_id"] == portfolio].set_index("bond_id")
        pd.testing.assert_series_equal(rows["before_usd"].reindex(offered.index), found, check_names=False)
        pd.testing.assert_series_equal(rows["after_usd"].reindex(offered.index), found - same.reindex(offered.index, fill_value=0.0), check_names=False)
        state = trellis.state_before(model, saved_id(run), portfolio_id=str(portfolio), snapshots=tmp_path, env_file=None)
        assert isinstance(state, Inventory)
        assert np.array(state.left) * 100_000 == pytest.approx(found.reindex(bonds, fill_value=0.0).to_numpy())


# insurance


def test_new_money_stays_inside_its_capital_and_its_naic_2_cap() -> None:
    data = frames("ins_new_money")
    bonds, insurers = data["taxable_universe"].set_index("bond_id"), data["portfolios"].set_index("portfolio_id")
    held = data["inflow_holdings"].join(bonds["c1_factor"], on="bond_id")
    used = (held["face_usd"] * held["book_price"] / 100 * held["c1_factor"]).groupby(held["portfolio_id"].astype(str)).sum()
    accepted = 0
    for params in [*mixtures("ins_new_money", 14), *(preset("ins_new_money", one.id) for one in spec_of("ins_new_money").presets)]:
        limits = module("ins_new_money").Params(**params)
        trades = solve("ins_new_money", list(insurers.index), **params).tables["proposals"].join(bonds["c1_factor"], on="bond_id")
        trades["book"] = trades["face_usd"] * trades["limit_price"] / 100
        for insurer, bought in trades.groupby(trades["portfolio_id"].astype(str)):
            account, charge = insurers.loc[insurer], float((bought["book"] * bought["c1_factor"]).sum())
            assert used[insurer] + charge <= account["c1_budget_usd"] * (1 + 1e-6), params
            assert charge / bought["book"].sum() <= limits.max_new_c1_pct + 1e-6, params
            assert bought.loc[bought["naic"].astype(str).str.startswith("2"), "book"].sum() / account["premium_usd"] <= limits.max_naic2_pct + 1e-6, params
            accepted += 1
    assert accepted > 20


def test_a_rebalance_stays_inside_its_capital_and_what_its_reserves_may_lose() -> None:
    data = frames("ins_alm_rebal")
    bonds, insurers = data["taxable_universe"].set_index("bond_id"), data["portfolios"].set_index("portfolio_id")
    holdings = data["alm_holdings"].assign(book=lambda held: held["face_usd"] * held["book_price"] / 100)
    accepted = 0
    for params in [*mixtures("ins_alm_rebal", 14), *(preset("ins_alm_rebal", one.id) for one in spec_of("ins_alm_rebal").presets)]:
        limits = module("ins_alm_rebal").Params(**params)
        for insurer, decision in decide_all("ins_alm_rebal", [str(one) for one in insurers.index], **params).items():
            if not decision.accepted:
                continue
            account, trades, impact = insurers.loc[insurer], decision.proposals.set_index("bond_id"), decision.tables["statutory_impact"].set_index("bond_id")
            sells, buys = (trades[trades["side"] == side] for side in ("Sell", "Buy"))
            own = holdings[holdings["portfolio_id"] == insurer].set_index("bond_id")
            book = own["book"].sub(sells["face_usd"] * own["book_price"].reindex(sells.index) / 100, fill_value=0.0)
            book = book.add(buys["face_usd"] * buys["limit_price"] / 100, fill_value=0.0)
            facts = bonds.loc[book.index]
            assert float((book * facts["c1_factor"]).sum()) <= limits.c1_ceiling * account["c1_budget_usd"] * (1 + 1e-6) + 1.0, params
            assert float(book[facts["naic"].astype(str).str.startswith("2")].sum() / book.sum()) <= limits.max_naic2_pct + 1e-5, params
            lost = impact["realized_gain_usd"].groupby(impact["reserve"].astype(str)).sum()
            assert -lost.get("IMR", 0.0) <= limits.imr_budget_scale * account["imr_loss_budget_usd"] + 1.0, params
            assert -lost.get("AVR", 0.0) <= limits.avr_budget_scale * account["avr_loss_budget_usd"] + 1.0, params
            assert limits.mode != "de_risk_sell_only" or buys.empty, params
            accepted += 1
    assert accepted > 20
