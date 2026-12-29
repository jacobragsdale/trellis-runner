"""The institutional accounts: four mandates that compete for the same dealer offers, and the pension plans whose
liabilities the hedging model matches."""

import numpy as np
import pandas as pd

from trellis_examples.market.benchmarks import benchmark_frames, member_weights
from trellis_examples.market.curves import TREASURY
from trellis_examples.market.taxable_accounts import holdings
from trellis_examples.market.taxables import taxable_universe
from trellis_examples.quant.curves import Curve
from trellis_examples.quant.ratings import SCORE

_MANDATES: tuple[tuple[str, str, str, float, float, int, float, dict[str, float]], ...] = (
    # id, mandate, benchmark, value, cash, wave, most high yield, how far its bonds have drifted
    ("PENSION", "Corporate Pension", "BM-LONG", 420e6, 14e6, 1, 0.0, {"T-06": 2.0, "C-13": 0.2, "C-18": 0.2}),
    ("ENDOWMENT", "Endowment", "BM-AGG", 185e6, 7e6, 2, 0.05, {"T-01": 2.0, "T-02": 2.0, "P-01": 0.2}),
    ("CORE-PLUS", "Core Plus Commingled", "BM-PLUS", 960e6, 41e6, 2, 0.12, {"T-01": 2.0, "T-05": 1.5, "P-06": 2.0}),
    ("SHORT-DUR", "Short-Duration Sleeve", "BM-SHORT", 265e6, 11e6, 3, 0.0, {"T-01": 2.0, "A-01": 2.0}),
)

_OFFERS: tuple[tuple[str, float, float], ...] = (
    # bond, face offered in millions, concession in basis points of price
    ("T-01", 250, 0.0), ("T-02", 250, 0.0), ("T-03", 300, 0.0), ("T-04", 250, 0.0), ("T-05", 300, 0.0), ("T-06", 150, 0.0), ("T-07", 200, 0.0), ("T-08", 250, 0.0),
    ("A-01", 20, 1.0), ("A-02", 25, 1.0), ("A-03", 15, 2.0), ("P-02", 45, 1.0), ("P-03", 60, 1.5), ("P-04", 60, 1.0), ("P-08", 30, 2.0),
    ("C-01", 9, 8.0), ("C-03", 14, 12.0), ("C-05", 12, 20.0), ("C-07", 10, 5.0), ("C-09", 8, 10.0), ("C-10", 11, 18.0), ("C-12", 9, 12.0), ("C-13", 13, 25.0),
    ("C-16", 10, 15.0), ("C-17", 8, 6.0), ("C-18", 10, 18.0), ("C-19", 14, 22.0), ("C-22", 12, 20.0), ("C-27", 9, 10.0), ("C-29", 7, 6.0), ("C-31", 10, 16.0), ("C-32", 8, 24.0),
    ("C-39", 4, 60.0), ("C-40", 6, 45.0), ("C-41", 8, 35.0), ("C-42", 4, 50.0), ("C-43", 9, 30.0), ("C-44", 7, 40.0),
)  # fmt: skip


def mandates() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(2_004)
    universe = taxable_universe()
    credit = universe.set_index("bond_id")["credit_status"]
    frames = benchmark_frames(universe)
    measured = frames["benchmarks"].set_index("benchmark_id")
    accounts, held = [], []
    for portfolio, kind, benchmark, value, cash, wave, high_yield, tilt in _MANDATES:
        accounts.append({"portfolio_id": portfolio, "mandate_name": kind, "benchmark_id": benchmark, "cash_usd": cash, "priority": wave, "max_high_yield": high_yield})
        weights = member_weights(universe, benchmark)
        weights = weights[(credit.loc[weights.index] == "Clear").to_numpy()]
        duration, risk = (float(measured[column].loc[benchmark]) for column in ("effective_duration", "dts"))
        size = int(rng.integers(26, 34))
        held.append(holdings(rng, portfolio, weights, value, size, tilt=tilt, piece=100_000, least=10, issuer_cap=0.04, near=(duration, 0.6), credit=(0.78 * risk, 0.92 * risk)))
    offers = pd.DataFrame([{"bond_id": bond, "offered_usd": size * 1e6, "concession_bps": concession / 1e4} for bond, size, concession in _OFFERS])
    return {"inst_mandates": pd.DataFrame(accounts), "inst_holdings": pd.concat(held, ignore_index=True), "dealer_offers": offers, "taxable_universe": universe, **frames}


_PLANS: tuple[tuple[str, str, float, float, float, float, float, float], ...] = (
    # id, plan, liabilities, funded status, growth assets' share, year benefits peak, how fast they fall, hedge ratio now
    ("PLAN-A", "Contoso Hourly Pension", 310e6, 0.73, 0.46, 9.0, 13.0, 0.41),
    ("PLAN-B", "Contoso Salaried Pension", 890e6, 0.82, 0.40, 13.0, 15.0, 0.55),
    ("PLAN-C", "Fabrikam Retirement Plan", 540e6, 0.89, 0.33, 6.0, 12.0, 0.70),
    ("PLAN-D", "Northwind Cash Balance Plan", 215e6, 0.95, 0.26, 3.0, 11.0, 0.72),
    ("PLAN-E", "Tailspin Legacy Pension", 1_240e6, 1.01, 0.18, 4.0, 11.0, 0.86),
    ("PLAN-F", "Litware Retirees Plan", 165e6, 1.07, 0.10, 1.0, 10.0, 1.12),
)
_AA_SPREAD = ((0.25, 0.0030), (2.0, 0.0038), (5.0, 0.0048), (10.0, 0.0062), (20.0, 0.0078), (30.0, 0.0084))


def discount_curve() -> pd.DataFrame:
    """The Treasury and the AA corporate zero curves, the second of which discounts a pension's benefits."""
    # PORT: replace with the plan actuary's discount curve.
    years = np.array(TREASURY.years, dtype=np.float64)
    treasury = np.array(TREASURY.rates, dtype=np.float64)
    terms, spreads = np.array(_AA_SPREAD, dtype=np.float64).T
    spread = np.interp(years, terms, spreads)
    return pd.DataFrame({"years": years, "treasury_rate": treasury, "aa_rate": np.round(treasury + spread, 6)})


def pension_plans() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(2_005)
    universe = taxable_universe()
    curve = discount_curve()
    aa = Curve(tuple(curve["years"]), tuple(curve["aa_rate"]))
    bonds = universe.set_index("bond_id")
    eligible = bonds[(bonds["years"] > 4) & (bonds["credit_status"] == "Clear") & (bonds["sleeve"].isin(["Treasury", "IG"])) & bonds["rating"].map(SCORE).le(SCORE["A-"])]
    kind = np.where(eligible["sector"] == "STRIPS", 0.22, np.where(eligible["sleeve"] == "Treasury", 0.40, 0.38))
    weights = pd.Series(kind, index=eligible.index) / pd.Series(kind, index=eligible.index).groupby(kind).transform("size")
    plans, held, benefits = [], [], []
    ages = np.arange(1, 51, dtype=np.float64)
    for portfolio, name, liabilities, funded, growth, peak, width, hedged in _PLANS:
        shape = np.where(ages <= peak, 1.0 - 0.012 * (peak - ages), np.exp(-((np.maximum(ages - peak, 0.0) / (1.45 * width)) ** 1.35)))
        present = float(shape @ aa.discount(ages - 0.5))
        paid = np.round(shape / present * liabilities, -3)
        benefits.append(pd.DataFrame({"portfolio_id": portfolio, "year": ages.astype(np.int64), "benefit_usd": paid})[paid > 0])
        owed = float(paid @ aa.discount(ages - 0.5))
        slope = float(paid @ aa.moved(-1e-4).discount(ages - 0.5) - paid @ aa.moved(1e-4).discount(ages - 0.5)) / 2e-4
        assets = funded * owed
        cash = round(0.006 * assets, -5)
        matching = assets * (1.0 - growth) - cash
        plans.append({"portfolio_id": portfolio, "plan_name": name, "growth_assets_usd": round(growth * assets, -5), "cash_usd": cash})
        held.append(holdings(rng, portfolio, weights, matching, int(rng.integers(14, 20)), piece=100_000, least=10, issuer_cap=0.045, near=(hedged * slope / matching, 0.15)))
    return {
        "pension_plans": pd.DataFrame(plans),
        "ldi_holdings": pd.concat(held, ignore_index=True),
        "liability_cashflows": pd.concat(benefits, ignore_index=True),
        "discount_curve": curve,
        "taxable_universe": universe,
    }
