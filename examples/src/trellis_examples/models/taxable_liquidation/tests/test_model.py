"""The liquidation's promises: the worst goes first, by its deadline, and no day floods the market."""

import pandas as pd
import pytest
from helpers import decide, decide_all, frames, own

ACCOUNTS = [f"EXIT-{number:02d}" for number in range(1, 7)]
DEADLINES = {"Restricted": 3, "Fallen angel": 6, "Watchlist": 10, "Over issuer cap": 10}


def holding(*bonds: tuple[str, float]) -> pd.DataFrame:
    return pd.DataFrame({"portfolio_id": "EXIT-01", "bond_id": [bond for bond, _ in bonds], "face_usd": [face for _, face in bonds]})


def test_every_forced_exit_is_gone_by_its_deadline() -> None:
    data = frames("taxable_liquidation")
    status = data["taxable_universe"].set_index("bond_id")["credit_status"].astype(str)
    for portfolio, decision in decide_all("taxable_liquidation", ACCOUNTS).items():
        assert decision.accepted, decision.why
        held = own(data["exit_holdings"], portfolio).set_index("bond_id")["face_usd"]
        forced = held[status[held.index] != "Clear"]
        sold = decision.proposals.set_index("bond_id")
        assert (sold["face_usd"].reindex(forced.index) == forced).all()
        assert (sold["last_day"] <= sold["urgency"].astype(str).map(DEADLINES)).all()


def test_no_day_sells_more_than_its_share_of_volume_or_of_the_account() -> None:
    data = frames("taxable_liquidation")
    volume = data["taxable_universe"].set_index("bond_id")["adv_usd"]
    for decision in decide_all("taxable_liquidation", ACCOUNTS).values():
        days = decision.tables["exit_schedule"]
        assert (days["face_usd"].to_numpy() <= 0.20 * volume[days["bond_id"]].to_numpy() + 1e-6).all()
        assert decision.tables["risk_shock"]["sold_usd"].max() <= 0.05 * decision.metrics["account_usd"] * (1 + 1e-6)
        dts = decision.tables["risk_shock"].sort_values("day")["dts"]
        assert (-dts.diff().dropna()).max() <= 0.15 * dts.iloc[0] * (1 + 1e-6)
        assert days.groupby("bond_id")["face_usd"].sum().to_dict() == pytest.approx(decision.proposals.set_index("bond_id")["face_usd"].to_dict())


def test_a_restricted_bond_sells_before_a_watchlist_one() -> None:
    held = holding(("C-37", 1_500_000.0), ("C-11", 1_500_000.0), ("T-03", 30_000_000.0))
    decision = decide("taxable_liquidation", "EXIT-01", {"exit_holdings": held}, max_daily_pct=0.02)
    days = decision.tables["exit_schedule"].groupby("bond_id")["day"]
    assert days.max()["C-37"] < days.max()["C-11"]


def test_an_issuer_over_the_cap_is_only_trimmed() -> None:
    held = holding(("C-02", 1_200_000.0), ("T-03", 10_000_000.0), ("T-05", 4_000_000.0))
    decision = decide("taxable_liquidation", "EXIT-01", {"exit_holdings": held})
    assert decision.accepted, decision.why
    trades = decision.proposals
    assert trades["bond_id"].tolist() == ["C-02"]
    assert trades["urgency"].tolist() == ["Over issuer cap"]
    total = decision.metrics["account_usd"]
    left = (1_200_000 - trades["face_usd"].sum()) * 1.02111
    assert 0.047 <= left / total <= 0.0501


def test_an_account_with_nothing_to_leave_is_left_alone() -> None:
    assert "it holds nothing it must leave" in decide("taxable_liquidation", "EXIT-01", {"exit_holdings": holding(("T-03", 10_000_000.0))}).why


def test_a_position_too_large_for_its_market_misses_its_deadline() -> None:
    held = holding(("C-38", 6_000_000.0), ("T-03", 200_000_000.0))
    decision = decide("taxable_liquidation", "EXIT-01", {"exit_holdings": held})
    assert not decision.accepted
    assert "restricted bonds left is $" in decision.why


def test_the_watchlist_can_be_kept() -> None:
    held = holding(("C-37", 1_000_000.0), ("C-11", 1_000_000.0), ("T-03", 30_000_000.0))
    decision = decide("taxable_liquidation", "EXIT-01", {"exit_holdings": held}, sell_watchlist=False)
    assert decision.proposals["bond_id"].tolist() == ["C-37"]


def test_a_deeper_impact_spreads_the_sales_over_more_days() -> None:
    held = holding(("C-35", 2_500_000.0), ("T-03", 200_000_000.0))
    fast, slow = (decide("taxable_liquidation", "EXIT-01", {"exit_holdings": held}, impact_bps=impact, max_dts_drop_pct=1.0).metrics for impact in (0.0, 500.0))
    assert fast["average_day"] < slow["average_day"]
