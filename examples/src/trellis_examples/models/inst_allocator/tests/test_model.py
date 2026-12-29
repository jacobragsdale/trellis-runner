"""The allocator's shared inventory: what each wave leaves the next, and how a wave divides an offer."""

from pathlib import Path

import numpy as np
import pytest
import trellis
from helpers import decide_all, fixture_folder, frames, saved_id, solve

from trellis_examples.models.inst_allocator import model
from trellis_examples.models.inst_allocator.model import Inventory, share_out

ACCOUNTS = ["PENSION", "ENDOWMENT", "CORE-PLUS", "SHORT-DUR"]


def test_the_accounts_together_take_no_more_than_dealers_offer() -> None:
    offered = frames("inst_allocator")["dealer_offers"].set_index("bond_id")["offered_usd"]
    for policy in ("waves", "sequential", "pooled"):
        run = solve("inst_allocator", ACCOUNTS, allocation_policy=policy)
        bought = run.tables["proposals"].query("side == 'Buy'").groupby("bond_id")["face_usd"].sum()
        assert set(bought.index) <= set(offered.index)
        assert (bought <= offered[bought.index]).all()
        assert (bought == offered[bought.index]).any(), "some offer is scarce enough to run out"


def test_each_wave_begins_with_what_the_last_one_left() -> None:
    run = solve("inst_allocator", ACCOUNTS)
    fills = run.tables["inventory_fills"].merge(
        run.tables["proposals"].query("side == 'Buy'").groupby(["portfolio_id", "bond_id"])["face_usd"].sum().rename("face_usd"), on=["portfolio_id", "bond_id"], how="left"
    )
    by_wave = fills.groupby(["bond_id", "wave"]).agg(before=("before_usd", "first"), after=("after_usd", "first"), taken=("taken_usd", "sum"))
    assert (by_wave["before"] - by_wave["after"]).to_numpy() == pytest.approx(by_wave["taken"].to_numpy(), abs=1.0)
    for _, waves in by_wave.groupby(level="bond_id"):
        assert waves["before"].to_numpy()[1:] == pytest.approx(waves["after"].to_numpy()[:-1], abs=1.0)


def test_state_before_an_account_is_the_inventory_the_waves_before_it_left(tmp_path: Path) -> None:
    run = trellis.run(model, data=fixture_folder("inst_allocator"), snapshots=tmp_path, env_file=None)
    offers = frames("inst_allocator")
    ids = sorted(offers["taxable_universe"]["bond_id"].astype(str))
    offered = offers["dealer_offers"].set_index("bond_id")["offered_usd"].reindex(ids, fill_value=0.0)
    first = trellis.state_before(model, saved_id(run), portfolio_id="PENSION", snapshots=tmp_path, env_file=None)
    assert first == Inventory(tuple(int(face // model.LOT) for face in offered))
    last = trellis.state_before(model, saved_id(run), portfolio_id="SHORT-DUR", snapshots=tmp_path, env_file=None)
    assert isinstance(last, Inventory)
    earlier = run.tables["proposals"].query("side == 'Buy' and portfolio_id != 'SHORT-DUR'").groupby("bond_id")["face_usd"].sum().reindex(ids, fill_value=0.0)
    assert np.array(last.left) * model.LOT == pytest.approx(((offered - earlier) // model.LOT * model.LOT).to_numpy())
    assert trellis.state_before(model, saved_id(run), group_id="wave-2", snapshots=tmp_path, env_file=None) != first


def test_the_last_in_line_gets_less_of_what_it_asks_for() -> None:
    late, early = (decide_all("inst_allocator", ACCOUNTS, line_up=line_up)["SHORT-DUR"].metrics for line_up in ("assigned", "reversed"))
    assert early["fill_ratio"] == pytest.approx(1.0)
    assert late["fill_ratio"] < 0.7


def test_the_policy_sets_the_plan() -> None:
    assert solve("inst_allocator", ACCOUNTS, allocation_policy="pooled").groups["group_id"].tolist() == ["wave-1"]
    assert solve("inst_allocator", ACCOUNTS, allocation_policy="waves").groups["group_id"].tolist() == ["wave-2"]
    assert solve("inst_allocator", ACCOUNTS, allocation_policy="sequential").groups.empty


def test_a_mandate_holds_only_the_high_yield_it_allows() -> None:
    data = frames("inst_allocator")
    high_yield = set(data["taxable_universe"].query("sleeve == 'HY'")["bond_id"])
    decisions = decide_all("inst_allocator", ACCOUNTS)
    for mandate in ("PENSION", "SHORT-DUR"):
        trades = decisions[mandate].proposals
        assert not set(trades.loc[trades["side"] == "Buy", "bond_id"]) & high_yield
    checks = decisions["CORE-PLUS"].tables["compliance"].set_index("rule_id")
    assert checks["actual"].loc["high_yield"] <= 0.12


def test_an_offer_asked_too_much_of_is_split_in_proportion() -> None:
    asked, left = np.array([[60, 0, 5], [30, 10, 5], [10, 10, 0]]), np.array([50, 40, 10])
    shares = share_out(asked, left)
    assert shares[:, 0].tolist() == [30, 15, 5]
    assert shares[:, 1].tolist() == [6, 16, 16], "an offer nobody is short of leaves the rest to share evenly"
    assert (shares.sum(axis=0) <= left).all()


def test_odd_lots_go_to_the_largest_fractions() -> None:
    assert share_out(np.array([[5], [3], [3]]), np.array([10]))[:, 0].tolist() == [4, 3, 3]
    rng = np.random.default_rng(7)
    for _ in range(200):
        asked, left = rng.integers(0, 40, size=(4, 6)), rng.integers(0, 80, size=6)
        shares, contested = share_out(asked, left), asked.sum(axis=0) > left
        assert (shares.sum(axis=0) <= left).all()
        assert (shares.sum(axis=0)[contested] == left[contested]).all()
        assert (shares[:, contested] <= asked[:, contested]).all()
        assert (shares[:, ~contested] >= asked[:, ~contested]).all()
