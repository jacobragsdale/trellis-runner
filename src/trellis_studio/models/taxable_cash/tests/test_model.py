"""The cash model's mandate limits, measured from the bonds an account ends with."""

import pandas as pd
import pytest
from helpers import Decision, decide, decide_all, frames, own

ACCOUNTS = [f"CASH-{number:02d}" for number in range(1, 9)]


def after(decision: Decision, holdings: pd.DataFrame, universe: pd.DataFrame, client: pd.DataFrame) -> tuple[pd.DataFrame, float]:
    """The bonds an account ends with, each with its market value, and the account's worth."""
    face = pd.concat([holdings.set_index("bond_id")["face_usd"], decision.proposals.set_index("bond_id")["face_usd"]]).groupby(level=0).sum()
    bonds = universe.set_index("bond_id").loc[face.index].assign(worth=lambda found: face * (found["price"] + found["accrued"]) / 100)
    before = universe.set_index("bond_id").loc[holdings["bond_id"]]
    return bonds, float(client["cash_usd"].sum()) + float((holdings["face_usd"].to_numpy() * (before["price"] + before["accrued"]).to_numpy() / 100).sum())


def test_every_account_ends_inside_its_limits() -> None:
    data = frames("taxable_cash")
    benchmarks = data["benchmarks"].set_index("benchmark_id")
    for portfolio, decision in decide_all("taxable_cash", ACCOUNTS).items():
        assert decision.accepted, decision.why
        client = data["portfolios"].set_index("portfolio_id").loc[portfolio]
        bonds, total = after(decision, own(data["cash_holdings"], portfolio), data["taxable_universe"], own(data["portfolios"], portfolio))
        weight = bonds["worth"] / total
        target = benchmarks.loc[client["benchmark_id"]]
        assert abs(float(weight @ bonds["effective_duration"]) - target["effective_duration"]) <= 0.35
        assert float(weight @ bonds["dts"]) <= 1.5 * target["dts"]
        corporate = bonds["sleeve"] == "IG"
        assert weight[corporate].groupby(bonds["issuer_id"][corporate]).sum().max() <= 0.06 + 1e-6
        assert decision.metrics["duration"] == pytest.approx(float(weight @ bonds["effective_duration"]), abs=1e-3)
        assert decision.proposals["net_money_usd"].sum() <= client["cash_usd"]
        assert decision.proposals["net_money_usd"].sum() >= 0.98 * client["cash_usd"]


def test_it_buys_nothing_out_of_favour() -> None:
    data = frames("taxable_cash")
    trades = pd.concat([decision.proposals for decision in decide_all("taxable_cash", ACCOUNTS).values()]).merge(data["taxable_universe"], on="bond_id")
    assert set(trades["side"]) == {"Buy"}
    assert set(trades["credit_status"].astype(str)) == {"Clear"}
    assert set(trades["sleeve"].astype(str)) <= {"Treasury", "Agency", "IG"}
    assert "STRIPS" not in set(trades["sector"].astype(str))


def test_a_clients_excluded_sector_is_left_out() -> None:
    clients = frames("taxable_cash")["portfolios"]
    financials = frames("taxable_cash")["taxable_universe"].query("sector == 'Financials'")["bond_id"]
    bought = decide_all("taxable_cash", ACCOUNTS)
    assert any(set(decision.proposals["bond_id"]) & set(financials) for decision in bought.values())
    clients["excluded_sector"] = pd.Categorical(["Financials"] * len(clients), categories=["Financials", "Energy", "Consumer"])
    without = decide_all("taxable_cash", ACCOUNTS, {"portfolios": clients.astype({"excluded_sector": "str"})})
    assert not any(set(decision.proposals["bond_id"]) & set(financials) for decision in without.values())


def test_tracking_the_curve_more_closely_costs_return() -> None:
    loose, tight = (decide("taxable_cash", "CASH-03", krd_penalty_bps=charge).metrics for charge in (0.0, 100.0))
    assert tight["tracking_error"] < loose["tracking_error"]
    assert tight["expected_return"] < loose["expected_return"]


def test_cash_that_buys_no_lot_is_rejected() -> None:
    clients = frames("taxable_cash", "CASH-01")["portfolios"].assign(cash_usd=4_000.0)
    assert "does not buy one lot" in decide("taxable_cash", "CASH-01", {"portfolios": clients}).why


def test_an_unknown_benchmark_is_rejected() -> None:
    clients = frames("taxable_cash", "CASH-01")["portfolios"].assign(benchmark_id="BM-NONE")
    assert "its benchmark, BM-NONE, is not in the data" in decide("taxable_cash", "CASH-01", {"portfolios": clients}).why


def test_an_account_that_cash_alone_cannot_bring_inside_its_limits_is_rejected() -> None:
    held = frames("taxable_cash", "CASH-01")["cash_holdings"]
    crowded = pd.concat([held, held.iloc[:1].assign(bond_id="C-20", face_usd=9_000_000.0)], ignore_index=True)
    decision = decide("taxable_cash", "CASH-01", {"cash_holdings": crowded})
    assert not decision.accepted
    assert "largest issuer" in decision.why
