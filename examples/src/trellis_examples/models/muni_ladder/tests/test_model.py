"""What the ladder builder promises a client, each checked against the universe rather than the model's own numbers."""

from collections.abc import Mapping

import pandas as pd
import pytest
from helpers import decide, decide_all, frames
from trellis.testing import frame

from trellis_examples.datasets.munis import MUNI_UNIVERSE
from trellis_examples.models.muni_ladder.tables import PORTFOLIOS

CA_CLIENT = {
    "portfolio_id": "P1",
    "home_state": "CA",
    "mandate": "National",
    "federal_rate": 0.37,
    "niit_rate": 0.038,
    "state_rate": 0.133,
    "amt_sensitive": False,
    "cash_usd": 1_000_000.0,
    "first_rung": 5,
    "last_rung": 5,
}
BOND = {
    "bond_id": "A",
    "issuer_id": "I-A",
    "issuer_name": "Contoso Water",
    "state": "TX",
    "sector": "GO",
    "security_type": "GO",
    "rating": "AA",
    "amt": False,
    "coupon": 0.05,
    "maturity_date": pd.Timestamp("2031-10-16"),
    "call_date": None,
    "call_price": None,
    "price": 108.0,
    "accrued": 0.0,
    "ytm": 0.03,
    "ytw": 0.03,
    "effective_duration": 4.5,
    "krd_2y": 0.0,
    "krd_5y": 4.5,
    "krd_10y": 0.0,
    "krd_20y": 0.0,
    "krd_30y": 0.0,
    "de_minimis_price": 98.75,
    "liquidity_score": 8.0,
    "bid_ask_pts": 0.3,
    "available_usd": 10_000_000.0,
}
ONE_BOND = {"max_issuer_pct": 1.0, "max_state_pct": 1.0, "max_amt_pct": 1.0}


def market(*bonds: Mapping[str, object], **client: object) -> dict[str, pd.DataFrame]:
    """One client, and a universe of a few bonds that all mature in five years."""
    return {"portfolios": frame(PORTFOLIOS, CA_CLIENT | client), "muni_universe": frame(MUNI_UNIVERSE, *bonds, default=BOND)}


def bought(changed: dict[str, pd.DataFrame], **params: object) -> set[str]:
    decision = decide("muni_ladder", "P1", changed, **ONE_BOND | params)
    assert decision.accepted, decision.why
    return set(decision.proposals["bond_id"].astype(str))


def test_a_client_buys_the_bond_that_pays_it_most_after_tax() -> None:
    own, other = {"bond_id": "CA", "state": "CA", "issuer_id": "I-1", "ytw": 0.030}, {"bond_id": "TX", "state": "TX", "issuer_id": "I-2", "ytw": 0.034}
    # in California 3.0% is worth 3.0 / (1 - 54.1%) = 6.54%, and Texas's 3.4% only 3.4 / (1 - 40.8%) = 5.74%
    assert bought(market(own, other)) == {"CA"}
    assert bought(market(own, other, home_state="TX", state_rate=0.0)) == {"TX"}
    tey = decide("muni_ladder", "P1", market(own, other), **ONE_BOND).proposals["tey"].iloc[0]
    assert tey == pytest.approx(0.030 / (1 - 0.37 - 0.038 - 0.133))


def test_a_client_who_pays_the_amt_never_holds_a_private_activity_bond() -> None:
    airport, water = {"bond_id": "AMT", "issuer_id": "I-1", "amt": True, "ytw": 0.040}, {"bond_id": "WATER", "issuer_id": "I-2", "ytw": 0.030}
    assert bought(market(airport, water)) == {"AMT"}
    assert bought(market(airport, water, amt_sensitive=True)) == {"WATER"}
    assert bought(market(airport, water), allow_amt=False) == {"WATER"}


def test_the_de_minimis_guard_leaves_a_discount_bond_whose_gain_is_taxed_as_income() -> None:
    # 5 full years to maturity put the line at 100 - 5 x 0.25 = 98.75
    discount, premium = {"bond_id": "BELOW", "issuer_id": "I-1", "price": 98.70, "ytw": 0.045}, {"bond_id": "ABOVE", "issuer_id": "I-2", "ytw": 0.030}
    assert bought(market(discount, premium)) == {"ABOVE"}
    near = discount | {"bond_id": "NEAR", "price": 99.0}
    assert bought(market(near, premium)) == {"ABOVE"}, "a quarter point above the line is inside the half-point cushion"
    assert bought(market(near, premium), de_minimis_buffer_pts=0.1) == {"NEAR"}


def test_a_ladder_with_an_empty_rung_is_rejected_with_the_rung() -> None:
    decision = decide("muni_ladder", "P1", market({"bond_id": "A"}, last_rung=6), **ONE_BOND)
    assert not decision.accepted
    assert "the 6-year rung needs $500,000: no bond passes" in decision.why


def test_a_client_whose_rungs_are_backwards_is_rejected() -> None:
    assert "its last rung, 3, comes before its first, 5" in decide("muni_ladder", "P1", market({"bond_id": "A"}, last_rung=3)).why


def test_an_issuer_cap_sends_the_rest_of_a_rung_to_the_next_bond() -> None:
    best, next_best = {"bond_id": "A", "issuer_id": "I-1", "ytw": 0.034}, {"bond_id": "B", "issuer_id": "I-2", "ytw": 0.031}
    decision = decide("muni_ladder", "P1", market(best, next_best), **ONE_BOND | {"max_issuer_pct": 0.6})
    money = decision.proposals.set_index("bond_id")["net_money_usd"]
    assert 550_000 < money["A"] <= 600_000
    assert money.sum() > 950_000


def test_a_ladder_that_pays_too_little_is_rejected() -> None:
    decision = decide("muni_ladder", "P1", market({"bond_id": "A", "ytw": 0.02}), min_tey_pct=0.05, **ONE_BOND)
    assert not decision.accepted
    assert "tax-equivalent yield is 3.38%, under the 5.00% asked for" in decision.why


def test_dealers_offers_limit_a_purchase() -> None:
    decision = decide("muni_ladder", "P1", market({"bond_id": "A", "available_usd": 300_000.0}), **ONE_BOND)
    assert not decision.accepted
    assert "the 5-year rung needs $1,000,000: whole lots of at least $25,000" in decision.why


def test_a_book_of_ladders_keeps_its_caps_and_lots() -> None:
    clients = [f"MUNI-{number:04d}" for number in range(1, 61)]
    found = decide_all("muni_ladder", clients)
    data = frames("muni_ladder", *clients)
    cash = data["portfolios"].set_index("portfolio_id")
    trades = pd.concat([decision.proposals for decision in found.values()]).merge(data["muni_universe"], on="bond_id")
    trades["share"] = trades["net_money_usd"] / trades["portfolio_id"].map(cash["cash_usd"])
    assert (trades.groupby("portfolio_id")["share"].sum() <= 1.0).all()
    assert trades.groupby(["portfolio_id", "issuer_id"])["share"].sum().max() <= 0.25 + 1e-9
    assert trades.loc[trades["amt"]].groupby("portfolio_id")["share"].sum().max() <= 0.20 + 1e-9
    away = trades[trades["state"].astype(str) != trades["portfolio_id"].map(cash["mandate"]).astype(str)]
    assert away.groupby(["portfolio_id", "state"], observed=True)["share"].sum().max() <= 0.45 + 1e-9
    assert (trades["face_usd"] % 5_000 == 0).all()
    assert trades["face_usd"].min() >= 25_000
    years = (trades["maturity_date"] - pd.Timestamp("2026-10-16")).dt.days / 365.25
    assert ((years - trades["rung"]).abs() <= 0.5).all()
