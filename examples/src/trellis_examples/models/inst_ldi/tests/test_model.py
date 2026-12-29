"""The hedge's arithmetic: the liability's dollar duration, the glide path, and what the trades do to both."""

import numpy as np
import pandas as pd
import pytest
from helpers import decide, decide_all, frames, own

from trellis_examples.models.inst_ldi.model import Params, hedge_target

PLANS = [f"PLAN-{letter}" for letter in "ABCDEF"]


@pytest.mark.parametrize(("funded", "target"), [(0.60, 0.50), (0.75, 0.50), (0.90, 0.75), (1.05, 1.0), (1.30, 1.0)])
def test_the_glide_path_hedges_more_as_a_plan_is_better_funded(funded: float, target: float) -> None:
    assert hedge_target(funded, Params()) == pytest.approx(target)
    assert hedge_target(funded, Params(hedge_tilt=0.1)) == pytest.approx(target + 0.1)


def discounted(benefits: pd.DataFrame, curve: pd.DataFrame, shift: float = 0.0) -> float:
    """A plan's benefits at the AA curve moved by `shift`, each paid at the middle of its year."""
    when = benefits["year"].to_numpy() - 0.5
    rate = np.interp(when, curve["years"], curve["aa_rate"]) + shift
    return float(benefits["benefit_usd"].to_numpy() @ (1 + rate / 2) ** (-2 * when))


def test_the_hedge_ratio_is_the_assets_dollar_duration_over_the_liabilitys() -> None:
    data = frames("inst_ldi")
    universe = data["taxable_universe"].set_index("bond_id")
    full = (universe["price"] + universe["accrued"]) / 100
    for plan, decision in decide_all("inst_ldi", PLANS).items():
        assert decision.accepted, decision.why
        benefits = own(data["liability_cashflows"], plan)
        owed = discounted(benefits, data["discount_curve"])
        dv01 = (discounted(benefits, data["discount_curve"], -1e-4) - discounted(benefits, data["discount_curve"], 1e-4)) / 2
        face = own(data["ldi_holdings"], plan).set_index("bond_id")["face_usd"]
        trades = decision.proposals.set_index("bond_id")
        face = face.add(trades["face_usd"].where(trades["side"] == "Buy", -trades["face_usd"]), fill_value=0.0)
        hedge = float((face * full[face.index]) @ universe["effective_duration"][face.index]) * 1e-4
        assert decision.metrics["liabilities_usd"] == pytest.approx(owed, rel=2e-3)
        assert decision.metrics["hedge_ratio"] == pytest.approx(hedge / dv01, rel=1e-2)
        assert abs(decision.metrics["hedge_ratio"] - decision.metrics["hedge_target"]) <= 0.02 + 1e-6
        assert decision.metrics["hedge_target"] == pytest.approx(hedge_target(decision.metrics["funded_status"], Params()))


def test_every_plan_ends_nearer_its_target_and_with_a_steadier_funded_status() -> None:
    for decision in decide_all("inst_ldi", PLANS).values():
        metrics = decision.metrics
        assert abs(metrics["hedge_ratio"] - metrics["hedge_target"]) <= abs(metrics["hedge_ratio_before"] - metrics["hedge_target"]) + 1e-9
        krd = decision.tables["liability_krd"]
        assert krd["after_usd"].sum() == pytest.approx(krd["target_usd"].sum(), rel=0.05)


def test_an_over_hedged_plan_sells_duration() -> None:
    metrics = decide("inst_ldi", "PLAN-F").metrics
    assert metrics["hedge_ratio_before"] > metrics["hedge_target"] + 0.05
    assert metrics["hedge_ratio"] < metrics["hedge_ratio_before"]


def test_credit_earns_carry_and_stops_at_its_cap() -> None:
    none, some = (decide("inst_ldi", "PLAN-D", max_credit_pct=cap).metrics for cap in (0.3, 0.6))
    assert none["credit_pct"] <= 0.3
    assert none["credit_carry"] < some["credit_carry"]


def test_a_hedge_out_of_reach_is_rejected() -> None:
    decision = decide("inst_ldi", "PLAN-A", least_hedged=0.9, max_turnover_pct=0.05)
    assert not decision.accepted
    assert "hedge ratio from target" in decision.why


def test_a_plan_with_no_benefits_is_rejected() -> None:
    nothing = frames("inst_ldi", "PLAN-A")["liability_cashflows"].iloc[:0]
    assert "it has no benefits to hedge" in decide("inst_ldi", "PLAN-A", {"liability_cashflows": nothing}).why
