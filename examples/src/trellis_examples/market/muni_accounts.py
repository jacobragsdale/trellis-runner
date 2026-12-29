"""The muni accounts: a thousand ladder clients, the taxable-gain clients the harvester works for, and clients who are
withdrawing cash."""

from datetime import timedelta

import numpy as np
import pandas as pd

from trellis_examples.market.curves import AS_OF
from trellis_examples.market.munis import STATE_TAX, muni_universe
from trellis_examples.quant.tax import NIIT

LADDER_CLIENTS = 1_000
_HOMES = {"CA": 0.18, "NY": 0.16, "NJ": 0.10, "MA": 0.08, "IL": 0.09, "VA": 0.06, "CO": 0.06, "WA": 0.06, "TX": 0.11, "FL": 0.10}
_BRACKETS = {0.24: 0.15, 0.32: 0.20, 0.35: 0.30, 0.37: 0.35}
_STATE_SHARE = {0.24: 0.62, 0.32: 0.75, 0.35: 0.9, 0.37: 1.0}
"""How much of its state's top rate a client in each federal bracket pays."""


def ladder_portfolios() -> pd.DataFrame:
    """The ladder's clients, MUNI-0001 to MUNI-1000: where each lives and pays tax, its cash, and the rungs it wants."""
    rng = np.random.default_rng(1_000)
    count = LADDER_CLIENTS
    home = rng.choice(list(_HOMES), size=count, p=list(_HOMES.values()))
    federal = rng.choice(list(_BRACKETS), size=count, p=list(_BRACKETS.values()))
    top = np.array([STATE_TAX[state] for state in home])
    # a client whose state exempts nothing worth having mostly takes a national ladder
    national = rng.random(count) < np.where(top > 0.045, 0.14, 0.62)
    cash = np.exp(rng.normal(13.75, 0.75, count))
    # no two clients are alike, so an amount past either end is drawn again rather than set to the end
    cash = np.select([cash < 250_000, cash > 5_000_000], [rng.uniform(250_000, 330_000, count), rng.uniform(4_000_000, 5_000_000, count)], cash)
    cash = np.round(cash / 100) * 100
    # a longer ladder has more rungs to fill with whole lots, so only a larger account is given one
    spans = np.array([(1, 5), (1, 7), (1, 10), (2, 12)])
    choice = rng.choice(4, size=count, p=[0.18, 0.24, 0.36, 0.22])
    choice = np.minimum(choice, np.select([cash < 330_000, cash < 480_000], [0, 1], 3))
    return pd.DataFrame(
        {
            "portfolio_id": [f"MUNI-{number:04d}" for number in range(1, count + 1)],
            "home_state": home,
            "mandate": np.where(national, "National", home),
            "federal_rate": federal,
            "niit_rate": np.where(federal >= 0.32, NIIT, 0.0),
            "state_rate": np.round(top * np.array([_STATE_SHARE[rate] for rate in federal]), 4),
            "amt_sensitive": rng.random(count) < 0.3,
            "cash_usd": cash,
            "first_rung": spans[choice, 0],
            "last_rung": spans[choice, 1],
        }
    )


# PORT: the two books below stand in for the custodian's tax lots and the last month's trades.


def _lots(rng: np.random.Generator, portfolio: str, home: str, count: int, value: float, *, drift: tuple[float, float], longest: float = 20.0) -> pd.DataFrame:
    """Tax lots of munis, mostly the client's own state's, bought over the last six years. `drift` is the mean and the
    spread of how far each has moved from its basis, as a fraction of it."""
    bonds = muni_universe()
    years = np.array([(when - AS_OF).days / 365.25 for when in bonds["maturity_date"]])
    weights = np.where(bonds["state"] == home, 5.0, 1.0) * np.where(bonds["amt"], 0.3, 1.0) * (years > 0.8) * (years <= longest)
    picked = np.sort(rng.choice(len(bonds), size=min(count, int((weights > 0).sum())), replace=False, p=weights / weights.sum()))
    shares = rng.dirichlet(np.full(count, 6.0))
    rows = []
    for number in range(count):
        # a few bonds are held in two lots, bought at different times
        bond = bonds.iloc[picked[number % len(picked)] if number < len(picked) - 2 else picked[number % 3]]
        held = int(rng.choice([rng.integers(20, 360), rng.integers(370, 2_100)], p=[0.35, 0.65]))
        moved = float(np.clip(rng.normal(*drift), -0.16, 0.12)) * (0.45 + 0.55 * min(float(bond["effective_duration"]) / 8.0, 1.0))
        rows.append(
            {
                "lot_id": f"{portfolio}-L{number + 1:02d}",
                "bond_id": bond["bond_id"],
                "face_usd": max(round(value * float(shares[number]) / (float(bond["price"]) / 100.0) / 5_000) * 5_000, 25_000),
                "basis_price": round(float(bond["price"]) / (1.0 + moved), 3),
                "acquired_date": AS_OF - timedelta(days=held),
            }
        )
    return pd.DataFrame(rows).astype({"face_usd": "float64"})


_TLH_CLIENTS: tuple[tuple[str, float, float, float, float, float, bool], ...] = (
    # home state, federal rate, account value, short gains, long gains, loss carried forward, pays the AMT
    ("CA", 0.37, 4_200_000, 85_000, 140_000, 0, False),
    ("NY", 0.37, 6_500_000, 0, 260_000, 0, True),
    ("NJ", 0.35, 2_100_000, 32_000, 18_000, 0, False),
    ("MA", 0.35, 3_300_000, 12_000, 95_000, 5_000, False),
    ("IL", 0.32, 1_600_000, 8_000, 22_000, 0, False),
    ("VA", 0.35, 2_700_000, 41_000, 0, 0, True),
    ("CO", 0.32, 1_900_000, 0, 48_000, 0, False),
    ("TX", 0.37, 5_100_000, 120_000, 210_000, 0, False),
    ("FL", 0.37, 7_400_000, 0, 330_000, 25_000, False),
    ("CA", 0.35, 1_400_000, 15_000, 9_000, 0, True),
    ("NY", 0.32, 2_400_000, 22_000, 36_000, 0, False),
    ("WA", 0.37, 3_800_000, 64_000, 77_000, 0, False),
)


def harvest_accounts() -> dict[str, pd.DataFrame]:
    """The harvester's clients, their lots, and what each has traded in the last month."""
    rng = np.random.default_rng(1_001)
    accounts, lots, trades = [], [], []
    for number, (home, federal, value, short, long, carried, pays_amt) in enumerate(_TLH_CLIENTS, 1):
        portfolio = f"TLH-{number:02d}"
        accounts.append(
            {
                "portfolio_id": portfolio,
                "home_state": home,
                "federal_rate": federal,
                "niit_rate": NIIT,
                "state_rate": round(STATE_TAX[home] * _STATE_SHARE[federal], 4),
                "amt_sensitive": pays_amt,
                "short_gains_ytd_usd": float(short),
                "long_gains_ytd_usd": float(long),
                "loss_carryforward_usd": float(carried),
            }
        )
        held = _lots(rng, portfolio, home, int(rng.integers(12, 19)), value, drift=(-0.035, 0.045))
        lots.append(held.assign(portfolio_id=portfolio))
        trades.append(_recent_trades(rng, held).assign(portfolio_id=portfolio))
    return {"tlh_portfolios": pd.DataFrame(accounts), "tlh_lots": _first(lots), "tlh_trades": _first(trades)}


def _recent_trades(rng: np.random.Generator, held: pd.DataFrame) -> pd.DataFrame:
    """Two purchases and a sale at a loss in the last 45 days. One purchase is of a bond the client still holds at a
    loss, so selling that lot now would be a wash sale."""
    bonds = muni_universe().set_index("bond_id")
    price = held["bond_id"].map(bonds["price"])
    losing = held[held["basis_price"] > price * 1.01]
    bought = losing.iloc[int(rng.integers(len(losing)))]["bond_id"] if len(losing) else held.iloc[0]["bond_id"]
    others = [bond for bond in bonds.index if bond not in set(held["bond_id"])]
    other, sold = (str(name) for name in rng.choice(others, size=2, replace=False))
    days = [int(rng.integers(4, 26)), int(rng.integers(32, 45)), int(rng.integers(3, 28))]
    faces = [float(5_000 * rng.integers(5, 20)) for _ in range(3)]
    return pd.DataFrame(
        {
            "trade_id": ["H1", "H2", "H3"],
            "bond_id": [bought, other, sold],
            "side": ["Buy", "Buy", "Sell"],
            "trade_date": [AS_OF - timedelta(days=back) for back in days],
            "face_usd": faces,
            "realized_gain_usd": [0.0, 0.0, -round(faces[2] * float(rng.uniform(0.01, 0.05)), 2)],
        }
    )


_WITHDRAWALS: tuple[tuple[str, float, float, float, float, float, float, float], ...] = (
    # home state, federal rate, account value, cash held, cash wanted, short gains, long gains, loss carried forward
    ("CA", 0.37, 3_100_000, 22_000, 400_000, 0, 0, 0),
    ("NY", 0.37, 5_600_000, 65_000, 1_250_000, 18_000, 42_000, 0),
    ("NJ", 0.35, 1_800_000, 11_000, 150_000, 0, -9_000, 0),
    ("MA", 0.35, 2_500_000, 40_000, 600_000, 0, 27_000, 12_000),
    ("IL", 0.32, 1_200_000, 5_000, 95_000, 0, 0, 0),
    ("VA", 0.35, 2_200_000, 18_000, 275_000, 6_000, 0, 0),
    ("CO", 0.32, 1_500_000, 9_000, 500_000, 0, 14_000, 0),
    ("TX", 0.37, 6_900_000, 120_000, 2_000_000, 55_000, 90_000, 0),
    ("FL", 0.37, 4_400_000, 30_000, 720_000, 0, 0, 40_000),
    ("WA", 0.35, 2_000_000, 14_000, 210_000, -12_000, 31_000, 0),
)


def withdrawal_accounts() -> dict[str, pd.DataFrame]:
    """The clients withdrawing cash, and their lots, most at a gain."""
    rng = np.random.default_rng(1_002)
    accounts, lots = [], []
    for number, (home, federal, value, cash, wanted, short, long, carried) in enumerate(_WITHDRAWALS, 1):
        portfolio = f"LIQ-{number:02d}"
        accounts.append(
            {
                "portfolio_id": portfolio,
                "home_state": home,
                "federal_rate": federal,
                "niit_rate": NIIT,
                "state_rate": round(STATE_TAX[home] * _STATE_SHARE[federal], 4),
                "cash_usd": float(cash),
                "withdrawal_usd": float(wanted),
                "short_gains_ytd_usd": float(short),
                "long_gains_ytd_usd": float(long),
                "loss_carryforward_usd": float(carried),
            }
        )
        lots.append(_lots(rng, portfolio, home, int(rng.integers(12, 19)), value, drift=(0.032, 0.036), longest=15.5).assign(portfolio_id=portfolio))
    return {"withdrawal_portfolios": pd.DataFrame(accounts), "withdrawal_lots": _first(lots)}


def _first(parts: list[pd.DataFrame]) -> pd.DataFrame:
    """The parts as one frame, `portfolio_id` first."""
    found = pd.concat(parts, ignore_index=True)
    return found[["portfolio_id", *(name for name in found.columns if name != "portfolio_id")]]
