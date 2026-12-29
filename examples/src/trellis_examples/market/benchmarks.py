"""Five benchmarks, each a rule over the taxable universe, with their risk and sector weights measured from it."""

import numpy as np
import pandas as pd

from trellis_examples.datasets.taxables import SECTORS
from trellis_examples.quant.keyrates import KRD_COLUMNS

# name, least and most years, the weight of each sleeve
BENCHMARKS: dict[str, tuple[str, float, float, dict[str, float]]] = {
    "BM-AGG": ("Contoso US Aggregate", 1.0, 31.0, {"Treasury": 0.44, "Agency": 0.03, "MBS": 0.27, "IG": 0.26}),
    "BM-INT": ("Contoso Intermediate Government/Credit", 1.0, 10.5, {"Treasury": 0.62, "Agency": 0.06, "IG": 0.32}),
    "BM-SHORT": ("Contoso 1-5 Year Government/Credit", 1.0, 5.2, {"Treasury": 0.66, "Agency": 0.08, "IG": 0.26}),
    "BM-LONG": ("Contoso Long Government/Credit", 12.0, 31.0, {"Treasury": 0.45, "IG": 0.55}),
    "BM-PLUS": ("Contoso US Universal", 1.0, 31.0, {"Treasury": 0.38, "Agency": 0.03, "MBS": 0.24, "IG": 0.26, "HY": 0.09}),
}


def member_weights(universe: pd.DataFrame, benchmark_id: str) -> pd.Series:
    """Each bond's weight in a benchmark, by its id. STRIPS and bonds the committee restricts are never members."""
    _, least, most, sleeves = BENCHMARKS[benchmark_id]
    eligible = universe[universe["years"].between(least, most) & (universe["sector"] != "STRIPS") & (universe["credit_status"] != "Restricted")]
    # an issuer's shorter bonds are the larger part of what it owes
    size = np.exp(-eligible["years"].to_numpy(dtype=np.float64) / 28.0)
    owed = pd.Series(size).groupby(eligible["sleeve"].astype(str).to_numpy()).transform("sum").to_numpy(dtype=np.float64)
    share = np.array([sleeves.get(str(sleeve), 0.0) for sleeve in eligible["sleeve"]])
    weight = share * size / owed
    return pd.Series(weight, index=eligible["bond_id"].to_numpy(), name="weight").loc[lambda found: found > 0]


def benchmark_frames(universe: pd.DataFrame, benchmark_ids: tuple[str, ...] = tuple(BENCHMARKS)) -> dict[str, pd.DataFrame]:
    """The `benchmarks` and `benchmark_sectors` datasets."""
    bonds = universe.set_index("bond_id")
    rows, sectors = [], []
    for benchmark_id in benchmark_ids:
        weights = member_weights(universe, benchmark_id)
        members = bonds.loc[weights.index]
        measured = {column: round(float(weights.to_numpy() @ members[column].to_numpy()), 6) for column in ("ytm", "oas", "effective_duration", *KRD_COLUMNS, "dts")}
        rows.append({"benchmark_id": benchmark_id, "benchmark_name": BENCHMARKS[benchmark_id][0], **measured})
        by_sector = weights.groupby(members["sector"].to_numpy()).sum()
        sectors += [{"benchmark_id": benchmark_id, "sector": sector, "weight": round(float(by_sector[sector]), 6)} for sector in SECTORS if sector in by_sector]
    return {"benchmarks": pd.DataFrame(rows), "benchmark_sectors": pd.DataFrame(sectors)}
