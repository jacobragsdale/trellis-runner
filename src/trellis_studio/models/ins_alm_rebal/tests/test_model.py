"""The rebalancer's reserves and budgets: which loss goes where, what it does to income, and what may be realized."""

import numpy as np
import pandas as pd
import pytest
from helpers import decide, decide_all, frames, own

INSURERS = [f"GA-{number:02d}" for number in range(1, 6)]


def test_a_sale_realizes_its_price_less_its_amortized_cost() -> None:
    data = frames("ins_alm_rebal")
    bonds = data["taxable_universe"].set_index("bond_id")
    for insurer, decision in decide_all("ins_alm_rebal", INSURERS).items():
        assert decision.accepted, decision.why
        impact = decision.tables["statutory_impact"].set_index("bond_id")
        sold = decision.proposals.query("side == 'Sell'").set_index("bond_id")["face_usd"]
        book = own(data["alm_holdings"], insurer).set_index("bond_id")
        bid = bonds["price"] * (1 - bonds["bid_ask_bps"])
        gain = sold * (bid[sold.index] - book["book_price"][sold.index]) / 100
        assert impact["realized_gain_usd"][sold.index].to_numpy() == pytest.approx(gain.to_numpy(), rel=1e-6, abs=1.0)


def test_only_a_deep_downgrade_is_charged_to_the_avr() -> None:
    impact = pd.concat([decision.tables["statutory_impact"] for decision in decide_all("ins_alm_rebal", INSURERS).values()])
    moved = impact["naic"].astype(str).str[0].astype(int) - impact["purchase_naic"].astype(str).str[0].astype(int)
    assert (np.where(moved.abs() > 1, "AVR", "IMR") == impact["reserve"].astype(str)).all()
    assert set(impact["reserve"].astype(str)) == {"IMR", "AVR"}, "the fixture has both kinds"


def test_the_imr_returns_a_loss_over_the_bonds_remaining_life_and_the_avr_never_does() -> None:
    bonds = frames("ins_alm_rebal")["taxable_universe"].set_index("bond_id")
    impact = pd.concat([decision.tables["statutory_impact"] for decision in decide_all("ins_alm_rebal", INSURERS).values()])
    years = bonds["years"][impact["bond_id"]].to_numpy().clip(min=1)
    expected = np.where(impact["reserve"].astype(str) == "IMR", impact["realized_gain_usd"] / years, 0.0)
    assert impact["yearly_release_usd"].to_numpy() == pytest.approx(expected, abs=1.0)


def test_each_reserve_keeps_to_its_own_budget() -> None:
    accounts = frames("ins_alm_rebal")["portfolios"].set_index("portfolio_id")
    for scale in (0.25, 1.0):
        for insurer, decision in decide_all("ins_alm_rebal", INSURERS, imr_budget_scale=scale, avr_budget_scale=scale, duration_band=3.0).items():
            impact, account = decision.tables["statutory_impact"], accounts.loc[insurer]
            by_reserve = impact.groupby(impact["reserve"].astype(str))["realized_gain_usd"].sum()
            assert -by_reserve.get("IMR", 0.0) <= scale * account["imr_loss_budget_usd"] + 1.0
            assert -by_reserve.get("AVR", 0.0) <= scale * account["avr_loss_budget_usd"] + 1.0
            assert by_reserve.sum() <= account["gain_budget_usd"] + 1.0


def test_a_negative_imr_stops_at_its_share_of_surplus() -> None:
    account = frames("ins_alm_rebal", "GA-01")["portfolios"]
    deep = account.assign(imr_balance_usd=-0.099 * account["surplus_usd"])
    decision = decide("ins_alm_rebal", "GA-01", {"portfolios": deep}, duration_band=3.0)
    assert decision.metrics["imr_to_surplus"] >= -0.10 - 1e-6
    assert decision.metrics["imr_change_usd"] > decide("ins_alm_rebal", "GA-01", duration_band=3.0).metrics["imr_change_usd"]


def test_a_larger_loss_budget_never_lowers_income() -> None:
    incomes = [decide("ins_alm_rebal", "GA-02", imr_budget_scale=scale).metrics["net_benefit_usd"] for scale in (0.5, 1.0, 2.0)]
    assert incomes == sorted(incomes)


def test_the_c1_ceiling_holds() -> None:
    for decision in decide_all("ins_alm_rebal", INSURERS).values():
        assert decision.metrics["c1_budget_used"] <= 1.0 + 1e-6
        lines = decision.tables["rbc_breakdown"]
        assert lines["c1_after_usd"].sum() == pytest.approx(decision.metrics["c1_after_usd"], rel=1e-6)


def test_de_risking_only_sells_and_frees_the_capital_it_is_asked_to() -> None:
    for decision in decide_all("ins_alm_rebal", INSURERS, mode="de_risk_sell_only", duration_band=1.5, avr_budget_scale=1.5).values():
        assert decision.accepted, decision.why
        assert set(decision.proposals["side"]) == {"Sell"}
        assert decision.metrics["c1_after_usd"] <= 0.92 * decision.metrics["c1_before_usd"] * (1 + 1e-6)


def test_de_risking_beyond_the_loss_budgets_is_rejected() -> None:
    decision = decide("ins_alm_rebal", "GA-01", mode="de_risk_sell_only", c1_release_pct=0.6, duration_band=3.0)
    assert not decision.accepted
    assert "c-1 capital released" in decision.why


def test_the_rule_adopted_for_2028_leaves_every_gain_in_the_imr() -> None:
    impact = pd.concat([decision.tables["statutory_impact"] for decision in decide_all("ins_alm_rebal", INSURERS, reserve_rule="category_2028").values()])
    assert set(impact.loc[impact["realized_gain_usd"] > 0, "reserve"].astype(str)) <= {"IMR"}


def test_an_insurer_with_no_bonds_is_rejected() -> None:
    nothing = frames("ins_alm_rebal", "GA-01")["alm_holdings"].iloc[:0]
    assert "it holds nothing to rebalance" in decide("ins_alm_rebal", "GA-01", {"alm_holdings": nothing}).why
