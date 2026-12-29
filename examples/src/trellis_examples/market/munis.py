"""The muni universe: 59 general obligation and essential-service bonds of ten states, one to twenty years long.

Localities and authorities are made up. Coupons are mostly the market's usual 5%, callable at par after ten years; a few
low-coupon bonds trade at a discount, some just above their de minimis price and some below it, where a buyer's gain is
taxed as income and the price gives way."""

import numpy as np
import pandas as pd

from trellis_examples.market.curves import MUNI
from trellis_examples.market.pricing import accrued, add_years, callable_price, risk, yield_of
from trellis_examples.quant.curves import Curve
from trellis_examples.quant.keyrates import KRD_COLUMNS
from trellis_examples.quant.tax import de_minimis_price

STATE_TAX: dict[str, float] = {
    "CA": 0.133, "NY": 0.109, "NJ": 0.1075, "MA": 0.09, "IL": 0.0495, "VA": 0.0575, "CO": 0.044, "WA": 0.0, "TX": 0.0, "FL": 0.0,
}  # fmt: skip
"""Each state's top rate on another state's muni interest."""
SPREAD: dict[str, float] = {"AAA": 0.0000, "AA+": 0.0010, "AA": 0.0018, "AA-": 0.0027, "A+": 0.0044, "A": 0.0056, "A-": 0.0071}
SCARCITY: dict[str, float] = {"CA": -0.0022, "NY": -0.0014, "MA": -0.0011, "NJ": 0.0006, "IL": 0.0038, "VA": -0.0003, "CO": 0.0001, "WA": 0.0, "TX": 0.0005, "FL": 0.0003}
"""What a state's own buyers give up in yield for its exemption, or are paid for its credit."""
DISCOUNT_PENALTY = 0.0035
"""The extra yield a bond under its de minimis price must pay."""

# state, issuer, sector, rating, coupon, years, call in years (None: not callable), subject to the AMT
_BONDS: tuple[tuple[str, str, str, str, float, float, float | None, bool], ...] = (
    ("CA", "Alder Bay Unified School District", "GO", "AA", 0.05, 2.8, None, False),
    ("CA", "Alder Bay Unified School District", "GO", "AA", 0.05, 8.8, None, False),
    ("CA", "Redhollow Water Authority", "Water & Sewer", "AAA", 0.05, 5.6, None, False),
    ("CA", "Redhollow Water Authority", "Water & Sewer", "AAA", 0.0525, 12.6, 9.6, False),
    ("CA", "Port of Marisol Airport", "Airport", "A+", 0.05, 7.5, None, True),
    ("CA", "City of Costa Verano", "GO", "AA+", 0.0285, 11.8, 6.8, False),
    ("CA", "City of Costa Verano", "GO", "AA+", 0.05, 1.2, None, False),
    ("CA", "Sierra Larga Power Agency", "Public Power", "AA-", 0.05, 1.7, None, False),
    ("NY", "Hudson Reach Transit Authority", "Transportation", "A+", 0.05, 6.1, None, False),
    ("NY", "Hudson Reach Transit Authority", "Transportation", "A+", 0.05, 11.1, 8.1, False),
    ("NY", "Lake Orison City School District", "GO", "AA", 0.05, 3.7, None, False),
    ("NY", "Empire Vale Water Finance Authority", "Water & Sewer", "AAA", 0.05, 9.7, None, False),
    ("NY", "Empire Vale Water Finance Authority", "Water & Sewer", "AAA", 0.03, 16.7, 6.7, False),
    ("NY", "Ferncliff Housing Agency", "Housing", "AA-", 0.0425, 4.6, None, True),
    ("NY", "Town of Millbrook Heights", "GO", "AAA", 0.05, 1.3, None, False),
    ("NJ", "Garden Ridge Turnpike Authority", "Transportation", "A+", 0.05, 5.2, None, False),
    ("NJ", "Garden Ridge Turnpike Authority", "Transportation", "A+", 0.05, 10.2, 8.2, False),
    ("NJ", "Borough of Larkfield", "GO", "AA", 0.04, 3.3, None, False),
    ("NJ", "Pine Hollow Sewerage Authority", "Water & Sewer", "AA+", 0.05, 7.8, None, False),
    ("NJ", "Garden Ridge Schools Construction", "Lease", "A", 0.05, 2.2, None, False),
    ("MA", "Commonwealth Bay Water Resources", "Water & Sewer", "AA+", 0.05, 6.8, None, False),
    ("MA", "Commonwealth Bay Water Resources", "Water & Sewer", "AA+", 0.05, 14.8, 9.8, False),
    ("MA", "Town of Quillham", "GO", "AAA", 0.04, 4.3, None, False),
    ("MA", "Northshore College Building Authority", "Higher Education", "AA", 0.05, 9.2, None, False),
    ("MA", "City of Eastwick", "GO", "AA+", 0.05, 1.8, None, False),
    ("IL", "Prairie Crossing Park District", "GO", "AA-", 0.05, 4.1, None, False),
    ("IL", "Prairie Crossing Park District", "GO", "AA-", 0.05, 8.1, None, False),
    ("IL", "Lakeshore Metropolitan Water District", "Water & Sewer", "AA+", 0.05, 11.1, 8.1, False),
    ("IL", "State Tollway of Greater Prairie", "Transportation", "AA-", 0.05, 6.2, None, False),
    ("IL", "Kestrel Field Airport", "Airport", "A", 0.05, 9.2, 7.2, True),
    ("VA", "Blue Hollow County", "GO", "AAA", 0.05, 3.2, None, False),
    ("VA", "Blue Hollow County", "GO", "AAA", 0.05, 7.2, None, False),
    ("VA", "Tidewell Sanitation District", "Water & Sewer", "AA+", 0.05, 10.3, 9.3, False),
    ("VA", "Commonwealth College Building", "Higher Education", "AA+", 0.0275, 8.9, None, False),
    ("CO", "Aspen Fork School District", "GO", "AA", 0.05, 5.1, None, False),
    ("CO", "Aspen Fork School District", "GO", "AA", 0.05, 12.1, 9.1, False),
    ("CO", "High Mesa Water Board", "Water & Sewer", "AAA", 0.05, 8.0, None, False),
    ("CO", "Front Range Regional Airport", "Airport", "AA-", 0.05, 6.1, None, True),
    ("CO", "City of Larimer Springs", "GO", "AA+", 0.04, 2.1, None, False),
    ("WA", "Cascade Sound Transit", "Transportation", "AAA", 0.05, 4.9, None, False),
    ("WA", "Cascade Sound Transit", "Transportation", "AAA", 0.05, 9.9, 8.9, False),
    ("WA", "Evergreen Basin Public Power", "Public Power", "AA-", 0.05, 7.7, None, False),
    ("WA", "Port of Skaalvik", "Airport", "A+", 0.05, 3.5, None, True),
    ("WA", "King Harbor School District", "GO", "AA+", 0.05, 1.6, None, False),
    ("TX", "Bluebonnet Independent School District", "GO", "AAA", 0.05, 2.3, None, False),
    ("TX", "Bluebonnet Independent School District", "GO", "AAA", 0.05, 6.3, None, False),
    ("TX", "Bluebonnet Independent School District", "GO", "AAA", 0.04, 15.3, 7.3, False),
    ("TX", "Brazos Bend Utility System", "Public Power", "AA-", 0.05, 8.5, None, False),
    ("TX", "Llano Flats Water District", "Water & Sewer", "AA", 0.05, 11.5, 8.5, False),
    ("TX", "Llano Flats Water District", "Water & Sewer", "AA", 0.05, 1.1, None, False),
    ("TX", "City of San Verde", "GO", "AAA", 0.05, 4.3, None, False),
    ("TX", "Pecos Junction Tollway", "Transportation", "A", 0.0275, 7.1, None, False),
    ("FL", "Citrus Coast School Board", "Lease", "AA-", 0.05, 3.7, None, False),
    ("FL", "Citrus Coast School Board", "Lease", "AA-", 0.05, 7.7, None, False),
    ("FL", "Sabal County", "GO", "AAA", 0.05, 0.9, None, False),
    ("FL", "Mangrove Key Water & Sewer", "Water & Sewer", "AA", 0.05, 5.0, None, False),
    ("FL", "Mangrove Key Water & Sewer", "Water & Sewer", "AA", 0.05, 10.0, 9.0, False),
    ("FL", "Palmetto International Airport", "Airport", "A+", 0.05, 8.9, 7.9, True),
    ("FL", "Sabal County Hospital District", "Healthcare", "A-", 0.05, 19.5, 9.5, False),
)


def muni_universe() -> pd.DataFrame:
    """A row per bond, as the `muni_universe` dataset holds it."""
    rng = np.random.default_rng(20261016)
    issuers: dict[str, int] = {}
    counts: dict[str, int] = {}
    rows = []
    for state, issuer, sector, rating, coupon, years, call, amt in _BONDS:
        number = issuers.setdefault(issuer, len(issuers) + 1)
        counts[state] = counts.get(state, 0) + 1
        spread = SPREAD[rating] + SCARCITY[state] + (0.0032 if amt else 0.0) + (0.0006 if sector in {"Lease", "Healthcare", "Housing"} else 0.0) + float(rng.normal(0.0, 0.0003))
        rows.append(
            {
                "bond_id": f"M-{state}{counts[state]:02d}",
                "issuer_id": f"MI-{number:03d}",
                "issuer_name": issuer,
                "state": state,
                "sector": sector,
                "security_type": "GO" if sector == "GO" else "Revenue",
                "rating": rating,
                "amt": amt,
                "coupon": coupon,
                "maturity_date": add_years(years),
                "call_date": add_years(call) if call is not None else None,
                "call_price": 100.0 if call is not None else None,
                **_values(coupon, years, spread, (call, 100.0) if call is not None else None),
                **_liquidity(rating, sector, amt=amt, coupon=coupon, luck=float(rng.uniform(-1.0, 1.0))),
                "available_usd": float(5_000 * rng.integers(200, 1_600)),
            }
        )
    return pd.DataFrame(rows).sort_values("bond_id", ignore_index=True)


def _values(coupon: float, years: float, spread: float, call: tuple[float, float] | None) -> dict[str, float]:
    line = de_minimis_price(years)

    def clean(extra: float) -> float:
        return callable_price(MUNI, coupon, years, spread + extra, call) - accrued(coupon, years)

    extra = DISCOUNT_PENALTY if clean(0.0) < line else 0.0

    def full(curve: Curve) -> float:
        return callable_price(curve, coupon, years, spread + extra, call)

    price = round(clean(extra), 3)
    to_maturity = yield_of(price, coupon, years)
    to_call = yield_of(price, coupon, call[0], redemption=call[1]) if call is not None else to_maturity
    found = risk(full, MUNI)
    return {
        "price": price,
        "accrued": round(accrued(coupon, years), 6),
        "ytm": round(to_maturity, 6),
        "ytw": round(min(to_maturity, to_call), 6),
        "effective_duration": round(found.duration, 4),
        **{column: round(value, 4) for column, value in zip(KRD_COLUMNS, found.krd, strict=True)},
        "de_minimis_price": line,
    }


def _liquidity(rating: str, sector: str, *, amt: bool, coupon: float, luck: float) -> dict[str, float]:
    """How easily a bond trades, 1 to 10, and what a round trip's half costs in points of price."""
    score = 9.0 - 0.55 * list(SPREAD).index(rating) - (1.0 if amt else 0.0) - (0.8 if sector in {"Lease", "Healthcare", "Housing"} else 0.0)
    score = min(max(score - (2.0 if coupon < 0.04 else 0.0) + luck, 1.0), 10.0)
    return {"liquidity_score": round(score, 1), "bid_ask_pts": round(0.95 - 0.075 * score, 3)}
