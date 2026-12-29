"""The insurers: their general accounts at amortized cost, the premium one set has to invest, and the capital and the
realized gain and loss budgets the other rebalances within."""

import math
from collections.abc import Hashable, Mapping
from typing import Any

import numpy as np
import pandas as pd

from trellis_examples.market.institutional import discount_curve
from trellis_examples.market.pricing import accrued, bullet
from trellis_examples.market.taxable_accounts import holdings
from trellis_examples.market.taxables import taxable_universe
from trellis_examples.quant.curves import Curve
from trellis_examples.quant.ratings import NAIC_OF, RATINGS, SCORE


def _book_price(bond: Mapping[Hashable, Any], book_yield: float) -> float:
    """The amortized cost at which a bond still earns `book_yield`."""
    if bond["sleeve"] == "MBS":
        return round(float(bond["price"]) * (1.0 + (bond["ytm"] - book_yield) * max(float(bond["effective_duration"]), 1.0)), 3)
    coupon, years = float(bond["coupon"]), float(bond["years"])
    times, flows = bullet(coupon, years)
    return round(float(flows @ (1.0 + book_yield / 2.0) ** (-2.0 * times)) - accrued(coupon, years), 3)


def _book(rng: np.random.Generator, portfolio_id: str, value: float, count: int, *, low_rates: float, extra: dict[str, float], high_yield: float = 0.03) -> pd.DataFrame:
    """A general account worth about `value`. `low_rates` is the share of it bought when yields were lower, and now worth
    less than its cost; `high_yield` the share, before the draw, bought below investment grade. `extra` adds bonds bought
    before they were downgraded."""
    universe = taxable_universe().set_index("bond_id")
    clean = universe[(universe["credit_status"] == "Clear") & (universe["sector"] != "STRIPS") & (universe["years"] > 1.5)]
    share = clean["sleeve"].map({"Treasury": 0.12, "Agency": 0.05, "MBS": 0.18, "IG": 0.62, "HY": high_yield})
    weights = share / clean["sleeve"].map(clean["sleeve"].value_counts())
    held = holdings(rng, portfolio_id, weights, value, count, piece=100_000, least=20, issuer_cap=0.045)
    held = pd.concat([held, pd.DataFrame({"portfolio_id": portfolio_id, "bond_id": list(extra), "face_usd": list(extra.values())})], ignore_index=True)
    bonds = {str(bond["bond_id"]): bond for bond in taxable_universe().to_dict("records")}
    rows = []
    for bond_id, face in zip(held["bond_id"].astype(str), held["face_usd"], strict=True):
        bond = bonds[bond_id]
        cheaper = rng.random() < low_rates
        moved = rng.uniform(0.004, 0.017) if cheaper else -rng.uniform(0.001, 0.007)
        book_yield = round(max(float(bond["ytm"]) - moved, 0.012), 5)
        # most were bought a notch or two better than they are now; the fallen ones as single A or BBB+
        better = int(rng.integers(5, 8)) if bond_id in extra else int(rng.choice([0, 0, 0, 1, 2]))
        bought = RATINGS[max(SCORE[str(bond["rating"])] - better, 0)] if bond["sleeve"] in {"IG", "HY"} else "AAA"
        cost = _book_price(bond, book_yield)
        rows.append({"portfolio_id": portfolio_id, "bond_id": bond_id, "face_usd": face, "book_price": cost, "book_yield": book_yield, "purchase_naic": NAIC_OF[bought]})
    return pd.DataFrame(rows).sort_values("bond_id", ignore_index=True)


def _measured(book: pd.DataFrame) -> tuple[float, float, float, float]:
    """A book's market value, duration, book value and C-1 charge."""
    bonds = taxable_universe().set_index("bond_id").loc[book["bond_id"]]
    face = book["face_usd"].to_numpy()
    worth = face * (bonds["price"] + bonds["accrued"]).to_numpy() / 100.0
    cost = face * book["book_price"].to_numpy() / 100.0
    return float(worth.sum()), float(worth @ bonds["effective_duration"].to_numpy() / worth.sum()), float(cost.sum()), float(cost @ bonds["c1_factor"].to_numpy())


def _policies(portfolio_id: str, value: float, duration: float) -> pd.DataFrame:
    """Payments over 45 years that are worth `value` and have `duration`, falling away at the pace that gives it."""
    rates = discount_curve()
    curve = Curve(tuple(rates["years"]), tuple(rates["aa_rate"]))
    years = np.arange(1, 46, dtype=np.float64)
    low, high = 1.0, 200.0
    paid = np.ones(len(years))
    for _ in range(60):
        pace = math.sqrt(low * high)
        paid = np.exp(-years / pace)
        worth = float(paid @ curve.discount(years - 0.5))
        found = float(paid @ curve.moved(-1e-4).discount(years - 0.5) - paid @ curve.moved(1e-4).discount(years - 0.5)) / (2e-4 * worth)
        low, high = (pace, high) if found < duration else (low, pace)
    paid = np.round(paid * value / float(paid @ curve.discount(years - 0.5)), -3)
    owed = paid > 0
    return pd.DataFrame({"portfolio_id": portfolio_id, "year": years[owed].astype(np.int64), "benefit_usd": paid[owed]})


_INFLOWS: tuple[tuple[str, str, float, float, float, float, float], ...] = (
    # id, insurer, general account, premium, crediting rate, how much longer its policies are than its assets, C-1 room
    ("LIFE-01", "Contoso Life", 1_850e6, 140e6, 0.0335, 0.35, 0.0125),
    ("LIFE-02", "Northwind Annuity", 960e6, 165e6, 0.0380, -0.20, 0.0100),
    ("LIFE-03", "Fabrikam Mutual Life", 2_700e6, 95e6, 0.0310, 0.55, 0.0140),
    ("LIFE-04", "Tailspin Retirement", 640e6, 70e6, 0.0385, 0.10, 0.0085),
    ("LIFE-05", "Litware Assurance", 1_320e6, 120e6, 0.0335, -0.45, 0.0110),
)


def inflow_accounts() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(2_006)
    accounts, held, policies = [], [], []
    for portfolio, name, value, premium, crediting, longer, room in _INFLOWS:
        book = _book(rng, portfolio, value, int(rng.integers(36, 46)), low_rates=0.7, extra={})
        worth, duration, cost, charge = _measured(book)
        accounts.append(
            {
                "portfolio_id": portfolio,
                "company_name": name,
                "surplus_usd": round(0.085 * cost, -5),
                "crediting_rate": crediting,
                "c1_budget_usd": round(charge + room * premium, -4),
                "premium_usd": premium,
            }
        )
        held.append(book)
        policies.append(_policies(portfolio, 0.94 * (worth + premium), duration + longer))
    return {
        "inflow_accounts": pd.DataFrame(accounts),
        "inflow_holdings": pd.concat(held, ignore_index=True),
        "inflow_policies": pd.concat(policies, ignore_index=True),
        "discount_curve": discount_curve(),
        "taxable_universe": taxable_universe(),
    }


_REBALANCES: tuple[tuple[str, str, float, float, float, float, float, dict[str, float]], ...] = (
    # id, insurer, general account, crediting rate, how much longer its policies are, C-1 budget over what it uses,
    # interest maintenance reserve as a share of surplus, bonds since downgraded
    ("GA-01", "Contoso Life", 1_650e6, 0.0335, 0.9, 0.99, 0.02, {"C-35": 34e6, "C-33": 21e6}),
    ("GA-02", "Northwind Annuity", 880e6, 0.0405, -0.8, 1.02, -0.05, {"C-36": 29e6}),
    ("GA-03", "Fabrikam Mutual Life", 2_350e6, 0.0310, 1.2, 0.97, 0.06, {"C-35": 47e6, "C-34": 31e6, "C-11": 12e6}),
    ("GA-04", "Tailspin Retirement", 590e6, 0.0385, 0.6, 1.00, 0.01, {"C-33": 21e6}),
    ("GA-05", "Litware Assurance", 1_240e6, 0.0360, -1.0, 1.01, -0.02, {"C-36": 42e6, "C-28": 10e6}),
)


def rebalance_accounts() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(2_007)
    accounts, held, policies = [], [], []
    for portfolio, name, value, crediting, longer, budget, reserve, fallen in _REBALANCES:
        book = _book(rng, portfolio, value, int(rng.integers(38, 48)), low_rates=0.72, extra=fallen, high_yield=0.008)
        worth, duration, cost, charge = _measured(book)
        surplus = round(0.085 * cost, -5)
        cash = round(0.006 * worth, -5)
        accounts.append(
            {
                "portfolio_id": portfolio,
                "company_name": name,
                "surplus_usd": surplus,
                "crediting_rate": crediting,
                "c1_budget_usd": round(budget * charge, -4),
                "cash_usd": cash,
                "imr_balance_usd": round(reserve * surplus, -4),
                "imr_loss_budget_usd": round(0.045 * surplus, -4),
                "avr_loss_budget_usd": round(0.012 * surplus, -4),
                "gain_budget_usd": round(0.03 * surplus, -4),
            }
        )
        held.append(book)
        policies.append(_policies(portfolio, 0.94 * (worth + cash), duration + longer))
    return {
        "alm_accounts": pd.DataFrame(accounts),
        "alm_holdings": pd.concat(held, ignore_index=True),
        "alm_policies": pd.concat(policies, ignore_index=True),
        "discount_curve": discount_curve(),
        "taxable_universe": taxable_universe(),
    }
