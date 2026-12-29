"""The harvester's tax rules: what is a wash sale, what may replace a bond, and what a loss is worth."""

from collections.abc import Mapping, Sequence

import pandas as pd
import pytest
from helpers import decide, decide_all, fixture, frames
from trellis.testing import frame

from trellis_examples.datasets.munis import MUNI_UNIVERSE
from trellis_examples.models.muni_tlh.tables import LOTS, PORTFOLIOS, TRADES

TODAY = pd.Timestamp("2026-10-16")
CLIENT = {
    "portfolio_id": "P1",
    "home_state": "TX",
    "federal_rate": 0.37,
    "niit_rate": 0.038,
    "state_rate": 0.0,
    "short_gains_ytd_usd": 100_000.0,
    "long_gains_ytd_usd": 100_000.0,
    "loss_carryforward_usd": 0.0,
    "amt_sensitive": False,
}
BOND = {
    "issuer_name": "Contoso Water",
    "state": "FL",
    "sector": "GO",
    "security_type": "GO",
    "rating": "AA",
    "amt": False,
    "coupon": 0.05,
    "maturity_date": pd.Timestamp("2034-10-16"),
    "call_date": None,
    "call_price": None,
    "price": 100.0,
    "accrued": 0.0,
    "ytm": 0.03,
    "ytw": 0.03,
    "effective_duration": 6.0,
    "krd_2y": 0.0,
    "krd_5y": 6.0,
    "krd_10y": 0.0,
    "krd_20y": 0.0,
    "krd_30y": 0.0,
    "de_minimis_price": 98.0,
    "liquidity_score": 8.0,
    "bid_ask_pts": 0.25,
    "available_usd": 10_000_000.0,
}
OLD, NEW = {"bond_id": "OLD", "issuer_id": "I-1"}, {"bond_id": "NEW", "issuer_id": "I-2"}
# held 200 days at a basis of 110, and worth 99.75 at the bid: a short-term loss of $10,250
LOT = {"portfolio_id": "P1", "lot_id": "L1", "bond_id": "OLD", "face_usd": 100_000.0, "basis_price": 110.0, "acquired_date": TODAY - pd.Timedelta(days=200)}
OPEN = {"max_turnover_pct": 1.0, "max_duration_drift": 1.0}
"""Lets an account of one lot sell it: what whole pieces leave in cash moves so small an account's duration a lot."""


def account(
    *bonds: Mapping[str, object], lots: Sequence[Mapping[str, object]] | None = None, trades: Sequence[Mapping[str, object]] | None = None, **client: object
) -> dict[str, pd.DataFrame]:
    return {
        "portfolios": frame(PORTFOLIOS, CLIENT | client),
        "tlh_lots": frame(LOTS, *(lots or [LOT])),
        "tlh_trades": frame(TRADES, *(trades or [])),
        "muni_universe": frame(MUNI_UNIVERSE, *(bonds or (OLD, NEW)), default=BOND),
    }


def trade(side: str, bond_id: str, days_ago: int, gain: float = 0.0) -> dict[str, object]:
    return {
        "portfolio_id": "P1",
        "trade_id": "T1",
        "bond_id": bond_id,
        "side": side,
        "trade_date": TODAY - pd.Timedelta(days=days_ago),
        "face_usd": 25_000.0,
        "realized_gain_usd": gain,
    }


def test_a_loss_is_sold_and_replaced() -> None:
    decision = decide("muni_tlh", "P1", account(), **OPEN)
    assert decision.accepted, decision.why
    assert decision.proposals.set_index("side")["bond_id"].to_dict() == {"Sell": "OLD", "Buy": "NEW"}
    [pair] = decision.tables["harvest_pairs"].itertuples()
    assert (pair.term, pair.loss_usd) == ("Short", pytest.approx(100_000 * (110.0 - 99.75) / 100))


def test_a_short_term_loss_saves_tax_at_the_short_term_rate() -> None:
    decision = decide("muni_tlh", "P1", account(), **OPEN)
    loss = 10_250.0
    assert decision.metrics["tax_saved_usd"] == pytest.approx(loss * (0.37 + 0.038))
    assert decision.metrics["tax_alpha_usd"] == pytest.approx(decision.metrics["tax_saved_usd"] - decision.metrics["cost_usd"])
    held = decide("muni_tlh", "P1", account(lots=[LOT | {"acquired_date": TODAY - pd.Timedelta(days=366)}]), **OPEN)
    assert held.metrics["tax_saved_usd"] == pytest.approx(loss * (0.20 + 0.038)), "held over a year, it offsets long-term gains"


def test_a_loss_beyond_the_years_gains_offsets_3000_of_income_and_carries_the_rest() -> None:
    decision = decide("muni_tlh", "P1", account(short_gains_ytd_usd=0.0, long_gains_ytd_usd=0.0), **OPEN)
    assert decision.metrics["tax_saved_usd"] == 0.0
    assert decision.metrics["carried_value_usd"] == pytest.approx(3_000 * 0.37 + 7_250 * 0.238 * 0.4)


@pytest.mark.parametrize(("days_ago", "washed"), [(1, True), (30, True), (31, False)])
def test_a_purchase_in_the_last_30_days_makes_the_loss_a_wash_sale(days_ago: int, *, washed: bool) -> None:
    decision = decide("muni_tlh", "P1", account(trades=[trade("Buy", "OLD", days_ago)]), **OPEN)
    assert decision.accepted is not washed
    assert decision.tables["tax_lots_impact"]["action"].tolist() == ["Wash sale" if washed else "Harvested"]


def test_a_fresh_lot_of_the_same_obligor_washes_an_older_ones_loss() -> None:
    twin = {"bond_id": "TWIN", "issuer_id": "I-1", "maturity_date": pd.Timestamp("2035-04-16")}
    fresh = {"portfolio_id": "P1", "lot_id": "L2", "bond_id": "TWIN", "face_usd": 25_000.0, "basis_price": 100.0, "acquired_date": TODAY - pd.Timedelta(days=10)}
    decision = decide("muni_tlh", "P1", account(OLD, NEW, twin, lots=[LOT, fresh]), **OPEN)
    assert not decision.accepted
    assert "wash sale" in decision.why


def test_a_bond_much_like_the_one_sold_never_replaces_it() -> None:
    twin = {"bond_id": "TWIN", "issuer_id": "I-1", "maturity_date": pd.Timestamp("2035-04-16"), "ytw": 0.05}
    assert "TWIN" not in set(decide("muni_tlh", "P1", account(OLD, NEW, twin), **OPEN).proposals["bond_id"])
    assert "has no replacement" in decide("muni_tlh", "P1", account(OLD, twin), **OPEN).why
    unlike = twin | {"coupon": 0.04, "maturity_date": pd.Timestamp("2036-10-16")}
    assert decide("muni_tlh", "P1", account(OLD, unlike), **OPEN).accepted, "another coupon and a maturity two years off is a different bond"


@pytest.mark.parametrize(("gain", "allowed"), [(-500.0, False), (500.0, True)])
def test_a_bond_sold_at_a_loss_last_week_is_not_bought_back(gain: float, *, allowed: bool) -> None:
    decision = decide("muni_tlh", "P1", account(trades=[trade("Sell", "NEW", 7, gain)]), **OPEN)
    assert decision.accepted is allowed


@pytest.mark.parametrize(
    "market",
    [
        account(OLD, NEW | {"rating": "A-"}),
        account(OLD, NEW | {"effective_duration": 7.5}),
        account(OLD, NEW | {"price": 98.1}),
        account(OLD, NEW | {"amt": True}, amt_sensitive=True),
        account(OLD, NEW | {"state": "TX"}, home_state="FL"),
    ],
    ids=["three notches lower", "a year and a half longer", "near its de minimis line", "taxed under the AMT", "of another state"],
)
def test_a_replacement_keeps_the_clients_risk_and_tax_status(market: dict[str, pd.DataFrame]) -> None:
    decision = decide("muni_tlh", "P1", market, **OPEN)
    assert decision.tables["tax_lots_impact"]["action"].tolist() == ["No replacement"]
    assert not decision.accepted


def test_a_harvest_that_saves_too_little_leaves_the_account_alone() -> None:
    decision = decide("muni_tlh", "P1", account(), min_tax_alpha_usd=5_000.0, **OPEN)
    assert not decision.accepted
    assert "under the $5,000 that makes it worth trading" in decision.why


def test_no_account_of_the_fixture_breaks_the_wash_sale_rule() -> None:
    accounts = fixture("muni_tlh").portfolio_ids
    assert accounts is not None
    data = frames("muni_tlh")
    recent = data["tlh_trades"][data["tlh_trades"]["trade_date"] >= TODAY - pd.Timedelta(days=30)]
    for portfolio, decision in decide_all("muni_tlh", list(accounts)).items():
        assert decision.accepted, decision.why
        trades = decision.proposals
        sold = set(trades.loc[(trades["side"] == "Sell") & (trades["realized_gain_usd"] < 0), "bond_id"])
        bought = set(trades.loc[trades["side"] == "Buy", "bond_id"])
        own = recent[recent["portfolio_id"] == portfolio]
        assert not sold & bought
        assert not sold & set(own.loc[own["side"] == "Buy", "bond_id"])
        assert not bought & set(own.loc[(own["side"] == "Sell") & (own["realized_gain_usd"] < 0), "bond_id"])
        assert decision.status("duration_drift") == "pass"
