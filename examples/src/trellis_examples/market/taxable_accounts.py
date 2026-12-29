"""The taxable SMA accounts: those with cash to invest, those that have drifted from their benchmark, and those holding
issuers they must leave."""

from collections.abc import Mapping

import numpy as np
import pandas as pd

from trellis_examples.market.benchmarks import benchmark_frames, member_weights
from trellis_examples.market.taxables import taxable_universe

PIECE = 5_000


def holdings(
    rng: np.random.Generator,
    portfolio_id: str,
    weights: pd.Series,
    value: float,
    count: int,
    *,
    tilt: Mapping[str, float] | None = None,
    piece: float = PIECE,
    least: float = 5,
    issuer_cap: float = 0.045,
    near: tuple[float, float] | None = None,
    credit: tuple[float, float] | None = None,
) -> pd.DataFrame:
    """About `count` positions worth `value`, drawn from a benchmark's members and near their weights. `tilt` multiplies
    the weight of the bonds it names, as a manager's view, or neglect, would. Of many draws it keeps the first with no
    untilted company over `issuer_cap`, and, given `near`, a duration within its second number of its first; given `credit`,
    a duration times spread within its two numbers."""
    universe = taxable_universe().set_index("bond_id").loc[weights.index]
    pull = (weights * pd.Series({bond: (tilt or {}).get(bond, 1.0) for bond in weights.index})).to_numpy()
    full = ((universe["price"] + universe["accrued"]) / 100.0).to_numpy()
    company = universe["sleeve"].isin(["IG", "HY"]).to_numpy() & ~universe.index.isin(list(tilt or {}))
    chance, best, found = np.sqrt(pull), np.inf, np.zeros(len(pull))
    for _ in range(400):
        chosen = rng.choice(len(pull), size=min(count, len(pull)), replace=False, p=chance / chance.sum())
        sized = np.zeros(len(pull))
        sized[chosen] = pull[chosen] * rng.uniform(0.6, 1.4, len(chosen))
        sized /= sized.sum()
        largest = pd.Series(sized[company]).groupby(universe["issuer_id"].to_numpy()[company]).sum().max()
        miss = max(float(largest) - issuer_cap, 0.0) * 20.0
        if near is not None:
            miss += max(abs(float(sized @ universe["effective_duration"].to_numpy()) - near[0]) - near[1], 0.0)
        if credit is not None:
            risk = float(sized @ universe["dts"].to_numpy())
            miss += max(credit[0] - risk, risk - credit[1], 0.0) / credit[1]
        if miss < best:
            best, found = miss, sized
        if miss <= 0.0:
            break
    held = np.flatnonzero(found)
    face = np.maximum(np.round(found[held] * value / full[held] / piece), least) * piece
    return pd.DataFrame({"portfolio_id": portfolio_id, "bond_id": weights.index[held], "face_usd": face}).sort_values("bond_id")


_CASH_ACCOUNTS: tuple[tuple[str, float, float, str | None], ...] = (
    # benchmark, value of holdings, cash, a sector the client leaves out
    ("BM-INT", 6_500_000, 1_250_000, None),
    ("BM-INT", 2_200_000, 2_800_000, "Energy"),
    ("BM-AGG", 11_000_000, 2_400_000, None),
    ("BM-SHORT", 4_800_000, 900_000, None),
    ("BM-AGG", 18_500_000, 5_200_000, "Energy"),
    ("BM-INT", 3_100_000, 420_000, None),
    ("BM-SHORT", 7_600_000, 3_100_000, "Consumer"),
    ("BM-LONG", 9_400_000, 1_700_000, None),
)


def cash_accounts() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(2_001)
    universe = taxable_universe()
    frames = benchmark_frames(universe)
    accounts, held = [], []
    for number, (benchmark, value, cash, left_out) in enumerate(_CASH_ACCOUNTS, 1):
        portfolio = f"CASH-{number:02d}"
        accounts.append({"portfolio_id": portfolio, "benchmark_id": benchmark, "cash_usd": float(cash), "excluded_sector": left_out})
        weights = member_weights(universe, benchmark)
        members = universe.set_index("bond_id").loc[weights.index]
        weights = weights[(members["sector"] != left_out) & (members["sleeve"] != "MBS") & (members["credit_status"] == "Clear")]
        middle = float(frames["benchmarks"].set_index("benchmark_id")["effective_duration"].loc[benchmark])
        held.append(holdings(rng, portfolio, weights, value, int(rng.integers(13, 20)), near=(middle, 0.45)))
    return {"cash_portfolios": pd.DataFrame(accounts), "cash_holdings": pd.concat(held, ignore_index=True), "taxable_universe": universe, **frames}


_DRIFTED: tuple[tuple[str, float, float, dict[str, float]], ...] = (
    # benchmark, value, cash, how far its bonds have drifted
    ("BM-AGG", 24_000_000, 260_000, {"T-01": 0.2, "T-05": 4.0, "C-04": 3.0, "C-16": 3.0}),
    ("BM-AGG", 15_500_000, 90_000, {"T-08": 0.1, "T-01": 4.0, "T-02": 3.0, "P-06": 3.0}),
    ("BM-INT", 9_200_000, 150_000, {"C-19": 4.0, "C-10": 3.0, "C-31": 3.0, "T-03": 0.4}),
    ("BM-INT", 31_000_000, 400_000, {"T-05": 0.1, "T-04": 0.2, "C-01": 3.0}),
    ("BM-SHORT", 8_800_000, 45_000, {"C-06": 4.0, "C-29": 3.0, "T-01": 0.4}),
    ("BM-LONG", 19_000_000, 310_000, {"T-08": 0.2, "C-20": 3.0, "C-13": 3.0}),
    ("BM-AGG", 42_000_000, 700_000, {"P-04": 4.0, "P-01": 0.1, "C-32": 3.0, "C-20": 3.0}),
    ("BM-INT", 12_400_000, 120_000, {}),
)


def drifted_accounts() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(2_002)
    universe = taxable_universe()
    accounts, held = [], []
    for number, (benchmark, value, cash, tilt) in enumerate(_DRIFTED, 1):
        portfolio = f"REBAL-{number:02d}"
        accounts.append({"portfolio_id": portfolio, "benchmark_id": benchmark, "cash_usd": float(cash)})
        weights = member_weights(universe, benchmark)
        weights = weights[(universe.set_index("bond_id").loc[weights.index, "credit_status"] == "Clear").to_numpy()]
        held.append(holdings(rng, portfolio, weights, value, int(rng.integers(17, 25)), tilt=tilt))
    return {"rebalance_portfolios": pd.DataFrame(accounts), "rebalance_holdings": pd.concat(held, ignore_index=True), "taxable_universe": universe, **benchmark_frames(universe)}


_LEAVING: tuple[tuple[str, float, float, dict[str, float]], ...] = (
    # benchmark, value of the sound part, its cash, and the face it holds of issuers it must leave
    ("BM-PLUS", 28_000_000, 300_000, {"C-37": 900_000, "C-33": 1_600_000, "C-11": 1_100_000}),
    ("BM-AGG", 52_000_000, 650_000, {"C-35": 2_400_000, "C-36": 1_850_000, "C-28": 1_500_000, "C-38": 700_000}),
    ("BM-INT", 14_000_000, 120_000, {"C-34": 750_000, "C-45": 900_000, "C-02": 1_300_000}),
    ("BM-PLUS", 36_500_000, 410_000, {"C-38": 1_250_000, "C-36": 1_400_000, "C-11": 800_000, "C-19": 2_300_000}),
    ("BM-AGG", 9_500_000, 80_000, {"C-33": 420_000, "C-28": 350_000}),
    ("BM-PLUS", 71_000_000, 900_000, {"C-37": 2_100_000, "C-35": 2_900_000, "C-34": 1_700_000, "C-45": 2_600_000, "C-16": 4_300_000}),
)


def leaving_accounts() -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(2_003)
    universe = taxable_universe()
    accounts, held = [], []
    for number, (benchmark, value, cash, leaving) in enumerate(_LEAVING, 1):
        portfolio = f"EXIT-{number:02d}"
        accounts.append({"portfolio_id": portfolio, "benchmark_id": benchmark, "cash_usd": float(cash)})
        weights = member_weights(universe, benchmark)
        clear = (universe.set_index("bond_id").loc[weights.index, "credit_status"] == "Clear").to_numpy() & ~weights.index.isin(list(leaving))
        # governments make up most of the sound part, so no sound issuer is near its cap by chance
        sound = holdings(rng, portfolio, weights[clear], value, int(rng.integers(20, 27)), tilt={bond: 2.5 for bond in weights.index if bond[0] in "TPA"})
        exits = pd.DataFrame({"portfolio_id": portfolio, "bond_id": list(leaving), "face_usd": [float(face) for face in leaving.values()]})
        held.append(pd.concat([sound, exits], ignore_index=True).sort_values("bond_id"))
    return {"exit_portfolios": pd.DataFrame(accounts), "exit_holdings": pd.concat(held, ignore_index=True), "taxable_universe": universe}
