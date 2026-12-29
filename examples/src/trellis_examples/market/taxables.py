"""The taxable universe: 72 Treasuries, STRIPS, agencies, mortgage pools, and corporate bonds from AAA to CCC+.

Every company is a made-up one. Four former investment-grade issuers have fallen to high yield, two are restricted by
the credit committee and three are on its watchlist, which is what the liquidation and Core Plus models act on."""

import math

import numpy as np
import pandas as pd

from trellis_examples.market.curves import TREASURY
from trellis_examples.market.pricing import BUMP, accrued, add_years, bullet, mortgage_flows, present_value, risk, roll_down, yield_of
from trellis_examples.quant.curves import Curve
from trellis_examples.quant.keyrates import KRD_COLUMNS
from trellis_examples.quant.ratings import C1_FACTOR, LOWEST_IG, NAIC_OF, SCORE

SPREAD_BP: dict[str, float] = {
    "AAA": 32, "AA+": 40, "AA": 47, "AA-": 54, "A+": 64, "A": 73, "A-": 84, "BBB+": 101, "BBB": 122, "BBB-": 158, "BB+": 215, "BB": 262,
    "BB-": 318, "B+": 372, "B": 445, "B-": 548, "CCC+": 760,
}  # fmt: skip
"""The spread of a ten-year bond of each rating, in basis points."""
EXPECTED_LOSS_BP: dict[str, float] = {
    "AAA": 0, "AA+": 1, "AA": 1, "AA-": 2, "A+": 3, "A": 4, "A-": 6, "BBB+": 9, "BBB": 13, "BBB-": 24, "BB+": 45, "BB": 66,
    "BB-": 98, "B+": 145, "B": 215, "B-": 320, "CCC+": 560,
}  # fmt: skip
"""A year's expected loss to default and downgrade, in basis points of price."""
SECTOR_BP: dict[str, float] = {"Financials": 9, "Technology": -8, "Industrials": 0, "Energy": 12, "Utilities": -3, "Healthcare": -2, "Consumer": 4}

# name, coupon, years
_TREASURIES: tuple[tuple[str, float, float], ...] = (
    ("US Treasury Note", 0.03625, 1.96), ("US Treasury Note", 0.03625, 2.8), ("US Treasury Note", 0.0375, 4.96), ("US Treasury Note", 0.0400, 6.96),
    ("US Treasury Note", 0.04125, 9.83), ("US Treasury Bond", 0.0450, 14.9), ("US Treasury Bond", 0.0475, 19.83), ("US Treasury Bond", 0.0475, 29.83),
    ("US Treasury Bond", 0.0300, 21.3),
)  # fmt: skip
_STRIPS: tuple[float, ...] = (5.08, 10.08, 15.08, 20.08, 25.08, 29.58)
_AGENCIES: tuple[tuple[str, float, float], ...] = (
    ("Federal Farm Lending Bank", 0.0385, 2.4), ("Federal Farm Lending Bank", 0.0400, 4.7), ("Home Mortgage Agency", 0.0425, 8.3), ("Home Mortgage Agency", 0.0480, 13.9),
)  # fmt: skip
# coupon, years left, option-adjusted spread in basis points, backed in full by the government
_POOLS: tuple[tuple[str, float, float, float, bool], ...] = (
    ("Agency Pool 30Y 2.5s", 0.025, 24.6, 28, False), ("Agency Pool 30Y 3.5s", 0.035, 25.8, 31, False), ("Agency Pool 30Y 4.5s", 0.045, 27.5, 36, False),
    ("Agency Pool 30Y 5.5s", 0.055, 28.9, 43, False), ("Agency Pool 30Y 6.0s", 0.060, 29.2, 47, False), ("Agency Pool 15Y 3.0s", 0.030, 11.2, 22, False),
    ("Government Pool 30Y 4.0s", 0.040, 26.4, 29, True), ("Government Pool 30Y 5.0s", 0.050, 28.4, 35, True),
)  # fmt: skip
# issuer, sector, rating, rating before, coupon, years, credit status
_CORPORATES: tuple[tuple[str, str, str, str, float, float, str], ...] = (
    ("Woodgrove Bank", "Financials", "A", "A", 0.0465, 3.4, "Clear"),
    ("Woodgrove Bank", "Financials", "A", "A", 0.0515, 9.4, "Clear"),
    ("Contoso Capital Markets", "Financials", "A-", "A-", 0.0480, 4.8, "Clear"),
    ("Contoso Capital Markets", "Financials", "A-", "A-", 0.0535, 10.1, "Clear"),
    ("Humongous Insurance", "Financials", "AA-", "AA-", 0.0520, 28.6, "Clear"),
    ("Fabrikam Consumer Finance", "Financials", "BBB", "BBB", 0.0510, 2.6, "Clear"),
    ("Litware Software", "Technology", "AA+", "AA+", 0.0410, 5.9, "Clear"),
    ("Litware Software", "Technology", "AA+", "AA+", 0.0495, 26.8, "Clear"),
    ("Relecloud Networks", "Technology", "A+", "A+", 0.0460, 7.6, "Clear"),
    ("Proseware Semiconductor", "Technology", "BBB+", "BBB+", 0.0505, 8.8, "Clear"),
    ("Adatum Data Systems", "Technology", "BBB-", "BBB-", 0.0530, 5.3, "Watchlist"),
    ("Tailspin Aerospace", "Industrials", "A-", "A-", 0.0470, 6.7, "Clear"),
    ("Tailspin Aerospace", "Industrials", "A-", "A-", 0.0545, 23.9, "Clear"),
    ("Consolidated Messenger", "Industrials", "A", "A", 0.0440, 2.9, "Clear"),
    ("Fincher Machinery", "Industrials", "A+", "A+", 0.0505, 18.7, "Clear"),
    ("Trey Rail Holdings", "Industrials", "BBB+", "BBB+", 0.0495, 9.9, "Clear"),
    ("Northwind Energy", "Energy", "AA-", "AA-", 0.0435, 4.4, "Clear"),
    ("Northwind Energy", "Energy", "AA-", "AA-", 0.0525, 24.8, "Clear"),
    ("Coho Midstream", "Energy", "BBB", "BBB", 0.0540, 9.2, "Clear"),
    ("Coho Midstream", "Energy", "BBB", "BBB", 0.0590, 20.6, "Clear"),
    ("City Power & Light", "Utilities", "A", "A", 0.0455, 7.1, "Clear"),
    ("City Power & Light", "Utilities", "A", "A", 0.0540, 27.7, "Clear"),
    ("Wingtip Electric", "Utilities", "A-", "A-", 0.0500, 13.2, "Clear"),
    ("Blue Yonder Gas", "Utilities", "BBB+", "BBB+", 0.0485, 5.6, "Clear"),
    ("Lamna Healthcare", "Healthcare", "AA", "AA", 0.0430, 6.2, "Clear"),
    ("Lamna Healthcare", "Healthcare", "AA", "AA", 0.0515, 29.1, "Clear"),
    ("VanArsdel Pharma", "Healthcare", "A", "A", 0.0480, 9.6, "Clear"),
    ("Bellows Hospital Group", "Healthcare", "BBB-", "BBB", 0.0525, 4.2, "Watchlist"),
    ("Fourth Coffee", "Consumer", "A-", "A-", 0.0445, 3.8, "Clear"),
    ("Wide World Importers", "Consumer", "AA", "AA", 0.0465, 11.4, "Clear"),
    ("Adventure Works Retail", "Consumer", "BBB", "BBB", 0.0520, 7.3, "Clear"),
    ("Munson Foods", "Consumer", "BBB+", "BBB+", 0.0560, 19.2, "Clear"),
    ("Southridge Media", "Consumer", "BB+", "BBB-", 0.0510, 6.4, "Fallen angel"),
    ("Alpine Lodging", "Consumer", "BB", "BBB-", 0.0535, 4.6, "Fallen angel"),
    ("Cronus Chemicals", "Industrials", "BB+", "BBB", 0.0495, 8.1, "Fallen angel"),
    ("Lucerne Telecom", "Technology", "BB-", "BBB-", 0.0560, 9.3, "Fallen angel"),
    ("Nod Paper & Packaging", "Industrials", "B+", "BB-", 0.0675, 5.2, "Restricted"),
    ("Margie Cruise Lines", "Consumer", "CCC+", "B", 0.0725, 3.9, "Restricted"),
    ("Graphic Outdoor Media", "Consumer", "B", "B", 0.0765, 5.8, "Clear"),
    ("First Up Staffing", "Industrials", "BB-", "BB-", 0.0690, 4.9, "Clear"),
    ("Liberty Drilling", "Energy", "BB", "BB", 0.0660, 6.6, "Clear"),
    ("Best For You Clinics", "Healthcare", "B+", "B+", 0.0710, 6.1, "Clear"),
    ("Phone Company Towers", "Technology", "BB+", "BB+", 0.0610, 7.4, "Clear"),
    ("Boulder Solar Yield", "Utilities", "BB", "BB", 0.0630, 5.5, "Clear"),
    ("Fabrikam Consumer Finance", "Financials", "BBB", "BBB", 0.0560, 6.9, "Watchlist"),
)
FULL_FAITH = {"Treasury", "STRIPS"}


def taxable_universe() -> pd.DataFrame:
    """A row per bond, as the `taxable_universe` dataset holds it."""
    rng = np.random.default_rng(20261017)
    rows = [
        *(_government(f"T-{place:02d}", name, "Treasury", coupon=coupon, years=years, spread=0.0) for place, (name, coupon, years) in enumerate(_TREASURIES, 1)),
        *(_government(f"S-{place:02d}", "US Treasury STRIPS", "STRIPS", coupon=0.0, years=years, spread=0.0006) for place, years in enumerate(_STRIPS, 1)),
        *(_government(f"A-{place:02d}", name, "Agency", coupon=coupon, years=years, spread=0.0014 + 0.00008 * years) for place, (name, coupon, years) in enumerate(_AGENCIES, 1)),
        *(_pool(f"P-{place:02d}", pool) for place, pool in enumerate(_POOLS, 1)),
    ]
    issuers: dict[str, int] = {}
    for place, bond in enumerate(_CORPORATES, 1):
        rows.append(_corporate(f"C-{place:02d}", issuers.setdefault(bond[0], len(issuers) + 1), bond, float(rng.normal(0.0, 0.00045))))
    frame = pd.DataFrame(rows)
    kinds = list(zip(frame["sleeve"].astype(str), frame["sector"].astype(str), strict=True))
    frame["adv_usd"] = [_volume(sleeve, sector, float(rng.uniform(0.75, 1.3))) for sleeve, sector in kinds]
    frame["inventory_usd"] = [_inventory(sleeve, sector, float(rng.uniform(0.5, 1.5))) for sleeve, sector in kinds]
    return frame.sort_values("bond_id", ignore_index=True)


def _government(bond_id: str, name: str, sector: str, *, coupon: float, years: float, spread: float) -> dict[str, object]:
    sleeve = "Agency" if sector == "Agency" else "Treasury"
    issuer = {"Treasury": "TI-UST", "STRIPS": "TI-UST"}.get(sector, f"TI-{name.split(maxsplit=1)[0].upper()[:3]}")
    half_spread = {"Treasury": 1.2, "STRIPS": 3.5, "Agency": 4.0}[sector] + 0.12 * years
    return _bond(
        bond_id,
        issuer,
        name,
        sector=sector,
        sleeve=sleeve,
        rating="AAA",
        before="AAA",
        coupon=coupon,
        years=years,
        spread=spread,
        status="Clear",
        half_spread_bp=half_spread,
        c1=0.0 if sector in FULL_FAITH else None,
    )


def _corporate(bond_id: str, number: int, bond: tuple[str, str, str, str, float, float, str], luck: float) -> dict[str, object]:
    issuer, sector, rating, before, coupon, years, status = bond
    slope = 0.55 + 0.45 * math.sqrt(min(years, 30.0) / 10.0)
    stress = {"Clear": 0.0, "Watchlist": 0.0045, "Fallen angel": 0.0060, "Restricted": 0.0110}[status]
    spread = (SPREAD_BP[rating] + SECTOR_BP[sector]) / 1e4 * slope + stress + luck
    sleeve = "IG" if SCORE[rating] <= LOWEST_IG else "HY"
    half_spread = (14.0 if sleeve == "IG" else 45.0) + 0.09 * spread * 1e4 + 0.5 * years
    return _bond(
        bond_id,
        f"TI-{number:03d}",
        issuer,
        sector=sector,
        sleeve=sleeve,
        rating=rating,
        before=before,
        coupon=coupon,
        years=years,
        spread=spread,
        status=status,
        half_spread_bp=half_spread,
    )


def _bond(
    bond_id: str,
    issuer_id: str,
    name: str,
    *,
    sector: str,
    sleeve: str,
    rating: str,
    before: str,
    coupon: float,
    years: float,
    spread: float,
    status: str,
    half_spread_bp: float,
    c1: float | None = None,
) -> dict[str, object]:
    times, flows = bullet(coupon, years)

    def full(curve: Curve) -> float:
        return present_value(curve, times, flows, spread)

    earned = accrued(coupon, years)
    price = round(full(TREASURY) - earned, 3)
    found = risk(full, TREASURY)
    spread_duration = 0.0 if sleeve == "Treasury" else found.duration
    return {
        "bond_id": bond_id,
        "issuer_id": issuer_id,
        "issuer_name": name,
        "sector": sector,
        "sleeve": sleeve,
        "rating": rating,
        "prior_rating": before,
        "naic": NAIC_OF[rating],
        "c1_factor": C1_FACTOR[NAIC_OF[rating]] if c1 is None else c1,
        "credit_status": status,
        "coupon": coupon,
        "maturity_date": add_years(years),
        "years": round(years, 3),
        "price": price,
        "accrued": round(earned, 6),
        "ytm": round(yield_of(price, coupon, years), 6),
        "oas": 0.0 if sleeve == "Treasury" else round(spread, 6),
        **_risk_columns(found.duration, found.krd),
        "spread_duration": round(spread_duration, 4),
        "dts": round(spread_duration * spread * 1e4, 2),
        "roll_down_12m": round(roll_down(coupon, years, spread), 6),
        "expected_loss_12m": EXPECTED_LOSS_BP[rating] / 1e4 if sleeve in {"IG", "HY"} else 0.0,
        "bid_ask_bps": round(half_spread_bp / 1e4, 6),
    }


def _pool(bond_id: str, pool: tuple[str, float, float, float, bool]) -> dict[str, object]:
    name, coupon, years, oas_bp, backed = pool
    spread = oas_bp / 1e4

    def full(curve: Curve) -> float:
        return present_value(curve, *mortgage_flows(coupon, years, curve), spread)

    price = round(full(TREASURY), 3)
    found = risk(full, TREASURY)
    times, flows = mortgage_flows(coupon, years, TREASURY)
    # its yield, from its projected payments: a pool has no maturity to solve to
    guess = np.linspace(0.01, 0.12, 2201)
    values = np.array([float(flows @ (1.0 + rate / 2.0) ** (-2.0 * times)) for rate in guess])
    spread_duration = -(present_value(TREASURY, times, flows, spread + BUMP) - present_value(TREASURY, times, flows, spread - BUMP)) / (2 * BUMP * price)
    life = float(flows @ times / flows.sum())
    return {
        "bond_id": bond_id,
        "issuer_id": "TI-GOV" if backed else "TI-AGY",
        "issuer_name": name,
        "sector": "Agency MBS",
        "sleeve": "MBS",
        "rating": "AAA",
        "prior_rating": "AAA",
        "naic": "1.A",
        "c1_factor": 0.0 if backed else C1_FACTOR["1.A"],
        "credit_status": "Clear",
        "coupon": coupon,
        "maturity_date": add_years(years),
        "years": round(years, 3),
        "price": price,
        "accrued": 0.0,
        "ytm": round(float(np.interp(-price, -values, guess)), 6),
        "oas": spread,
        **_risk_columns(found.duration, found.krd),
        "spread_duration": round(spread_duration, 4),
        "dts": round(spread_duration * oas_bp, 2),
        "roll_down_12m": round(0.35 * found.duration * float(TREASURY.at(life) - TREASURY.at(max(life - 1.0, 0.25))), 6),
        "expected_loss_12m": 0.0,
        "bid_ask_bps": round((5.0 + 0.1 * abs(price - 100.0)) / 1e4, 6),
    }


def _risk_columns(duration: float, krd: tuple[float, ...]) -> dict[str, float]:
    return {"effective_duration": round(duration, 4), **{column: round(value, 4) for column, value in zip(KRD_COLUMNS, krd, strict=True)}}


def _volume(sleeve: str, sector: str, luck: float) -> float:
    """What trades in a bond on an average day."""
    base = {"Treasury": 900e6, "Agency": 60e6, "MBS": 250e6, "IG": 9e6, "HY": 4.5e6}[sleeve]
    return float(round((120e6 if sector == "STRIPS" else base) * luck, -5))


def _inventory(sleeve: str, sector: str, luck: float) -> float:
    """What dealers show for sale: ample in Treasuries, and a few blocks in a corporate bond."""
    base = {"Treasury": 150e6, "Agency": 25e6, "MBS": 40e6, "IG": 9e6, "HY": 5e6}[sleeve]
    return float(round((60e6 if sector == "STRIPS" else base) * luck, -5))
