"""The synthetic market agrees with itself: a bond's yields, durations and ratings all follow from its price."""

import numpy as np
import pandas as pd
import pytest

from trellis_examples.datasets.munis import STATES
from trellis_examples.market.benchmarks import BENCHMARKS, member_weights
from trellis_examples.market.munis import muni_universe
from trellis_examples.market.pricing import yield_of
from trellis_examples.market.taxables import taxable_universe
from trellis_examples.quant.keyrates import KRD_COLUMNS
from trellis_examples.quant.ratings import C1_FACTOR, NAIC_OF
from trellis_examples.quant.tax import de_minimis_price

AS_OF = pd.Timestamp("2026-10-16")


@pytest.fixture(scope="module")
def munis() -> pd.DataFrame:
    return muni_universe()


@pytest.fixture(scope="module")
def taxables() -> pd.DataFrame:
    return taxable_universe()


def test_the_muni_universe_spans_what_the_models_must_handle(munis: pd.DataFrame) -> None:
    assert 50 <= len(munis) <= 65
    assert set(munis["state"]) == set(STATES)
    assert munis["coupon"].between(0.0275, 0.0525).all()
    assert munis["amt"].sum() >= 4
    assert munis["call_date"].notna().sum() >= 8
    cushion = munis["price"] - munis["de_minimis_price"]
    assert (cushion < 0).sum() >= 2, "some discount bonds are past the de minimis line"
    assert cushion.between(0, 1).sum() >= 1, "and some are near it"
    assert (munis["price"] > 105).sum() >= 20


def test_a_munis_yields_and_tax_line_follow_from_its_price(munis: pd.DataFrame) -> None:
    years = (pd.to_datetime(munis["maturity_date"]) - AS_OF).dt.days / 365.25
    assert (munis["ytw"] <= munis["ytm"] + 1e-6).all()
    assert munis["de_minimis_price"].to_numpy() == pytest.approx([de_minimis_price(left + 0.003) for left in years])
    yields = [yield_of(price, coupon, left) for price, coupon, left in zip(munis["price"], munis["coupon"], years, strict=True)]
    assert yields == pytest.approx(munis["ytm"].tolist(), abs=2e-4)


def test_the_taxable_universe_spans_what_the_models_must_handle(taxables: pd.DataFrame) -> None:
    assert 65 <= len(taxables) <= 80
    assert set(taxables["sleeve"]) == {"Treasury", "Agency", "MBS", "IG", "HY"}
    assert {"Clear", "Watchlist", "Fallen angel", "Restricted"} == set(taxables["credit_status"])
    assert taxables.loc[taxables["sector"] == "STRIPS", "years"].max() > 29
    fallen = taxables[taxables["credit_status"] == "Fallen angel"]
    assert fallen["prior_rating"].str.startswith("BBB").all()
    assert fallen["rating"].str.startswith("BB").all()


@pytest.mark.parametrize("name", ["munis", "taxables"])
def test_key_rate_durations_add_up_to_the_duration(name: str, request: pytest.FixtureRequest) -> None:
    bonds = request.getfixturevalue(name)
    assert bonds[list(KRD_COLUMNS)].sum(axis=1).to_numpy() == pytest.approx(bonds["effective_duration"].to_numpy(), abs=5e-3)


def test_a_bonds_capital_charge_follows_from_its_rating(taxables: pd.DataFrame) -> None:
    assert (taxables["naic"] == taxables["rating"].map(NAIC_OF)).all()
    backed = taxables["c1_factor"] == 0
    assert set(taxables.loc[backed, "sector"]) == {"Treasury", "STRIPS", "Agency MBS"}
    assert taxables.loc[~backed, "c1_factor"].to_numpy() == pytest.approx(taxables.loc[~backed, "naic"].map(C1_FACTOR).to_numpy())


def test_dts_is_spread_duration_times_spread(taxables: pd.DataFrame) -> None:
    corporate = taxables[taxables["sleeve"].isin(["IG", "HY"])]
    assert corporate["dts"].to_numpy() == pytest.approx((corporate["spread_duration"] * corporate["oas"] * 1e4).to_numpy(), rel=2e-3)


@pytest.mark.parametrize("benchmark", BENCHMARKS)
def test_a_benchmarks_weights_add_up_and_leave_out_what_it_cannot_hold(benchmark: str, taxables: pd.DataFrame) -> None:
    weights = member_weights(taxables, benchmark)
    assert float(weights.sum()) == pytest.approx(1.0)
    members = taxables.set_index("bond_id").loc[weights.index]
    assert "STRIPS" not in set(members["sector"])
    assert "Restricted" not in set(members["credit_status"])
    assert np.isfinite(weights.to_numpy()).all()
