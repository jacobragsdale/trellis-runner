"""The liquidator's promises: the cash is raised, no dust is left, and the cheapest lots for tax go first."""

from collections.abc import Mapping

import pandas as pd
import pytest
from helpers import decide, decide_all, fixture, frames
from trellis.testing import frame

from trellis_examples.models.muni_liquidity.tables import LOTS, PORTFOLIOS

TODAY = pd.Timestamp("2026-10-16")
CLIENT = {
    "portfolio_id": "P1",
    "home_state": "TX",
    "federal_rate": 0.37,
    "niit_rate": 0.038,
    "state_rate": 0.0,
    "short_gains_ytd_usd": 0.0,
    "long_gains_ytd_usd": 0.0,
    "loss_carryforward_usd": 0.0,
    "cash_usd": 5_000.0,
    "withdrawal_usd": 100_000.0,
}
LONG_AGO, LATELY = TODAY - pd.Timedelta(days=900), TODAY - pd.Timedelta(days=100)
FREE = {"rung_drift_penalty_bps": 0.0, "max_cost_pct": 0.5}


def account(*lots: Mapping[str, object], **client: object) -> dict[str, pd.DataFrame]:
    """A client whose lots are all of the fixture's `M-TX02`, bid near 113.5, unless they say otherwise."""
    default = {"portfolio_id": "P1", "bond_id": "M-TX02", "face_usd": 200_000.0, "basis_price": 113.5, "acquired_date": LONG_AGO}
    return {"portfolios": frame(PORTFOLIOS, CLIENT | client), "withdrawal_lots": frame(LOTS, *lots, default=default), "muni_universe": frames("muni_liquidity")["muni_universe"]}


def sold(changed: dict[str, pd.DataFrame], **params: object) -> dict[str, float]:
    decision = decide("muni_liquidity", "P1", changed, **FREE | params)
    assert decision.accepted, decision.why
    return dict(zip(decision.proposals["lot_id"].astype(str), decision.proposals["face_usd"], strict=True))


def test_a_lot_at_a_loss_goes_before_one_at_a_gain() -> None:
    assert set(sold(account({"lot_id": "GAIN", "basis_price": 95.0}, {"lot_id": "LOSS", "basis_price": 125.0}))) == {"LOSS"}


def test_a_long_term_gain_goes_before_the_same_gain_held_for_less_than_a_year() -> None:
    assert set(sold(account({"lot_id": "NEW", "basis_price": 100.0, "acquired_date": LATELY}, {"lot_id": "OLD", "basis_price": 100.0}))) == {"OLD"}


def test_short_term_gains_already_taken_make_a_short_term_loss_the_one_to_sell() -> None:
    lots = ({"lot_id": "FLAT"}, {"lot_id": "SHORT-LOSS", "basis_price": 120.0, "acquired_date": LATELY})
    assert set(sold(account(*lots, short_gains_ytd_usd=50_000.0))) == {"SHORT-LOSS"}


def test_a_lot_sold_in_part_keeps_a_round_lot() -> None:
    left = {"FLAT": 60_000.0, "DEAR": 200_000.0}
    lots = ({"lot_id": "FLAT", "face_usd": 60_000.0}, {"lot_id": "DEAR", "face_usd": 200_000.0, "basis_price": 104.0})
    found = sold(account(*lots, withdrawal_usd=50_000.0))
    # $45,000 of the flat lot would leave $15,000, so it can give no more than $35,000, and the dear lot the rest
    assert found["FLAT"] == 35_000.0
    assert all(left[lot] - face == 0 or left[lot] - face >= 25_000 for lot, face in found.items())


def test_a_withdrawal_no_set_of_whole_lots_can_meet_is_rejected() -> None:
    decision = decide("muni_liquidity", "P1", account({"lot_id": "A", "face_usd": 40_000.0}, withdrawal_usd=30_000.0), **FREE)
    assert not decision.accepted
    assert "no set of whole lots raises $30,000 to $37,500 while keeping $25,000" in decision.why


def test_cash_on_hand_is_used_first() -> None:
    assert "already covers" in decide("muni_liquidity", "P1", account({"lot_id": "A"}, cash_usd=200_000.0)).why
    decision = decide("muni_liquidity", "P1", account({"lot_id": "A", "face_usd": 300_000.0}, cash_usd=45_000.0), **FREE)
    assert decision.metrics["needed_usd"] == 60_000.0, "all but the $5,000 reserve goes to the withdrawal"


def test_an_account_too_small_for_its_withdrawal_is_rejected() -> None:
    assert "selling every lot raises $22" in decide("muni_liquidity", "P1", account({"lot_id": "A"}, withdrawal_usd=500_000.0)).why


def test_a_dear_withdrawal_waits_for_a_person() -> None:
    changed = account({"lot_id": "A", "basis_price": 80.0, "acquired_date": LATELY})
    decision = decide("muni_liquidity", "P1", changed, max_cost_pct=0.05)
    assert not decision.accepted
    assert "allowed without a review" in decision.why


def test_every_account_of_the_fixture_raises_its_cash_at_the_tax_it_reports() -> None:
    accounts = fixture("muni_liquidity").portfolio_ids
    assert accounts is not None
    data = frames("muni_liquidity")
    lots = data["withdrawal_lots"].merge(data["muni_universe"], on="bond_id")
    for portfolio, decision in decide_all("muni_liquidity", list(accounts)).items():
        assert decision.accepted, decision.why
        client = data["portfolios"].set_index("portfolio_id").loc[portfolio]
        trades = decision.proposals.merge(lots[lots["portfolio_id"] == portfolio], on="lot_id", suffixes=("", "_lot"))
        raised = (trades["face_usd"] * (trades["price"] - trades["bid_ask_pts"] + trades["accrued"]) / 100).sum()
        needed = client["withdrawal_usd"] - max(client["cash_usd"] - 5_000, 0)
        assert needed <= raised <= needed + 7_500
        left = trades["face_usd_lot"] - trades["face_usd"]
        assert ((left == 0) | (left >= 25_000)).all()
        gain = trades["face_usd"] * (trades["price"] - trades["bid_ask_pts"] - trades["basis_price"]) / 100
        short = (TODAY - trades["acquired_date"]).dt.days <= 365
        assert decision.metrics["short_gain_usd"] == pytest.approx(gain[short].sum())
        assert decision.metrics["long_gain_usd"] == pytest.approx(gain[~short].sum())
        assert decision.metrics["tax_avoided_usd"] >= -1.0, "it never costs more tax than selling a share of every lot"
