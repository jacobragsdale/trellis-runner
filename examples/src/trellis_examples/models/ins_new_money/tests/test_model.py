"""The new-money model's statutory arithmetic: book yield, the NAIC's C-1 charge, and the caps on both."""

import pandas as pd
import pytest
from helpers import decide, decide_all, frames

INSURERS = [f"LIFE-{number:02d}" for number in range(1, 6)]


def bought() -> pd.DataFrame:
    """Every insurer's purchases, with each bond's own columns and what it adds to book value."""
    data = frames("ins_new_money")
    decisions = decide_all("ins_new_money", INSURERS)
    assert all(decision.accepted for decision in decisions.values())
    trades = pd.concat([decision.proposals for decision in decisions.values()]).drop(columns="naic").merge(data["taxable_universe"], on="bond_id")
    premium = data["portfolios"].set_index("portfolio_id")["premium_usd"]
    return trades.assign(book=trades["face_usd"] * trades["limit_price"] / 100, premium=trades["portfolio_id"].map(premium))


def test_each_purchase_is_charged_its_naic_factor_on_its_book_value() -> None:
    trades = bought()
    assert trades["c1_charge_usd"].to_numpy() == pytest.approx((trades["book"] * trades["c1_factor"]).to_numpy())
    charge = trades.groupby("portfolio_id")["c1_charge_usd"].sum() / trades.groupby("portfolio_id")["book"].sum()
    assert charge.max() <= 0.0075 + 1e-6


def test_the_naic_2_and_issuer_caps_hold() -> None:
    trades = bought()
    share = trades["book"] / trades["premium"]
    assert share[trades["naic"].astype(str).str.startswith("2.")].groupby(trades["portfolio_id"]).sum().max() <= 0.45 + 1e-6
    corporate = trades["sleeve"] == "IG"
    assert share[corporate].groupby([trades["portfolio_id"], trades["issuer_id"]]).sum().max() <= 0.07 + 1e-6
    assert set(trades["credit_status"].astype(str)) == {"Clear"}
    assert (trades.groupby("portfolio_id")["net_money_usd"].sum() <= trades.groupby("portfolio_id")["premium"].first()).all()


def test_the_new_moneys_yield_is_its_purchases_weighted_by_book_value() -> None:
    decision = decide("ins_new_money", "LIFE-01")
    trades = decision.proposals
    book = trades["face_usd"] * trades["limit_price"] / 100
    assert decision.metrics["book_yield"] == pytest.approx(float((book * trades["book_yield"]).sum() / book.sum()), abs=1e-6)
    crediting = frames("ins_new_money", "LIFE-01")["portfolios"]["crediting_rate"].iloc[0]
    assert decision.metrics["spread_over_crediting"] == pytest.approx(decision.metrics["book_yield"] - crediting, abs=1e-9)


def test_a_tighter_capital_ceiling_gives_up_yield() -> None:
    yields = [decide("ins_new_money", "LIFE-01", max_new_c1_pct=ceiling).metrics["book_yield"] for ceiling in (0.003, 0.006, 0.01)]
    assert yields[0] < yields[1] <= yields[2]


def test_dearer_capital_moves_purchases_up_in_quality() -> None:
    free, dear = (decide("ins_new_money", "LIFE-01", cost_of_capital=cost, max_new_c1_pct=0.05).metrics for cost in (0.0, 0.3))
    assert dear["new_c1_pct"] < free["new_c1_pct"]


def test_an_insurer_with_no_capital_left_is_rejected() -> None:
    poor = frames("ins_new_money", "LIFE-01")["portfolios"].assign(c1_budget_usd=1_000_000.0)
    decision = decide("ins_new_money", "LIFE-01", {"portfolios": poor})
    assert not decision.accepted
    assert "c-1" in decision.why


def test_a_spread_too_thin_for_the_crediting_rate_is_rejected() -> None:
    dear = frames("ins_new_money", "LIFE-02")["portfolios"].assign(crediting_rate=0.05)
    assert "spread over crediting rate" in decide("ins_new_money", "LIFE-02", {"portfolios": dear}).why


def test_an_insurer_with_no_policies_is_rejected() -> None:
    nothing = frames("ins_new_money", "LIFE-01")["inflow_policies"].iloc[:0]
    assert "no policy cash flows" in decide("ins_new_money", "LIFE-01", {"inflow_policies": nothing}).why
