"""The rebalancer: what it closes, what it may trade, and when it leaves an account alone."""

import pandas as pd
import pytest
from helpers import decide, decide_all, frames, own

ACCOUNTS = [f"REBAL-{number:02d}" for number in range(1, 9)]


def test_every_account_ends_inside_its_limits() -> None:
    data = frames("taxable_rebalance")
    universe = data["taxable_universe"].set_index("bond_id")
    full = (universe["price"] + universe["accrued"]) / 100
    for portfolio, decision in decide_all("taxable_rebalance", ACCOUNTS).items():
        assert decision.accepted, decision.why
        client = data["portfolios"].set_index("portfolio_id").loc[portfolio]
        held = own(data["rebalance_holdings"], portfolio).set_index("bond_id")["face_usd"].reindex(universe.index, fill_value=0.0)
        total = client["cash_usd"] + float(held @ full)
        trades = decision.proposals.set_index("bond_id")
        signed = trades["face_usd"].where(trades["side"] == "Buy", -trades["face_usd"]).reindex(universe.index, fill_value=0.0)
        face = held + signed
        weight = face * full / total
        assert (face >= -1e-6).all(), "it never sells more than it holds"
        assert ((face < 1) | (face >= 50_000) | (signed == 0)).all(), "a position it trades is whole, or gone"
        benchmark = data["benchmarks"].set_index("benchmark_id").loc[client["benchmark_id"]]
        assert abs(float(weight @ universe["effective_duration"]) - benchmark["effective_duration"]) <= 0.25
        assert 0.7 <= float(weight @ universe["dts"]) / benchmark["dts"] <= 1.5
        sold = trades[trades["side"] == "Sell"]
        assert float(sold["face_usd"] @ full[sold.index]) / total <= 0.20 + 1e-6
        money = trades["net_money_usd"].where(trades["side"] == "Sell", -trades["net_money_usd"]).sum()
        assert 0 <= (client["cash_usd"] + money) / total <= 0.01 + 1e-6


def test_it_buys_nothing_on_the_watchlist() -> None:
    universe = frames("taxable_rebalance")["taxable_universe"]
    trades = pd.concat([decision.proposals for decision in decide_all("taxable_rebalance", ACCOUNTS).values()]).merge(universe, on="bond_id")
    assert set(trades.loc[trades["side"] == "Buy", "credit_status"].astype(str)) == {"Clear"}


def test_the_gain_it_reports_is_the_return_it_adds_less_the_cost() -> None:
    metrics = decide("taxable_rebalance", "REBAL-03").metrics
    assert metrics["return_after"] - metrics["return_before"] == pytest.approx(metrics["yield_change"] + metrics["roll_change"] - metrics["loss_change"], abs=1e-6)
    assert metrics["net_gain_bps"] == pytest.approx(metrics["return_after"] - metrics["return_before"] - metrics["cost_bps"], abs=1e-6)


def test_dearer_trading_means_less_of_it() -> None:
    free, plain, dear = (decide_all("taxable_rebalance", ACCOUNTS, cost_weight=weight) for weight in (0.0, 1.0, 5.0))
    for account in ACCOUNTS:
        assert dear[account].metrics["cost_usd"] < plain[account].metrics["cost_usd"] <= free[account].metrics["cost_usd"]


def test_too_little_turnover_leaves_an_account_outside_its_band() -> None:
    decision = decide("taxable_rebalance", "REBAL-02", max_turnover_pct=0.02)
    assert not decision.accepted
    assert "duration from benchmark" in decision.why


def test_an_account_inside_its_limits_is_left_alone_unless_trading_adds_enough() -> None:
    data = frames("taxable_rebalance", "REBAL-03")
    first = decide("taxable_rebalance", "REBAL-03")
    face = data["rebalance_holdings"].set_index("bond_id")["face_usd"]
    trades = first.proposals.set_index("bond_id")
    moved = face.add(trades["face_usd"].where(trades["side"] == "Buy", -trades["face_usd"]), fill_value=0.0)
    held = pd.DataFrame({"portfolio_id": "REBAL-03", "bond_id": moved[moved > 0].index, "face_usd": moved[moved > 0].to_numpy()})
    decision = decide("taxable_rebalance", "REBAL-03", {"rebalance_holdings": held}, min_improvement_bps=50.0)
    assert not decision.accepted


def test_an_account_with_no_bonds_is_rejected() -> None:
    nothing = frames("taxable_rebalance", "REBAL-01")["rebalance_holdings"].iloc[:0]
    assert "it holds nothing to rebalance" in decide("taxable_rebalance", "REBAL-01", {"rebalance_holdings": nothing}).why
