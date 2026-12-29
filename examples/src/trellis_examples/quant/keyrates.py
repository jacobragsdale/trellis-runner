"""The five key rates every model measures curve risk at, and arithmetic over them."""

from collections.abc import Sequence
from typing import Literal, cast

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from trellis_examples.rows import choices

type KeyRate = Literal["2Y", "5Y", "10Y", "20Y", "30Y"]
type TenorBucket = Literal["0-3Y", "3-7Y", "7-15Y", "15-25Y", "25Y+"]

KEY_RATES = cast("tuple[KeyRate, ...]", choices(KeyRate))
KEY_YEARS = (2.0, 5.0, 10.0, 20.0, 30.0)
KRD_COLUMNS = tuple(f"krd_{tenor.lower()}" for tenor in KEY_RATES)
TENOR_BUCKETS = cast("tuple[TenorBucket, ...]", choices(TenorBucket))

type Floats = NDArray[np.float64]


def krd_matrix(bonds: pd.DataFrame) -> Floats:
    """A row per bond and a column per key rate, in years."""
    return bonds[list(KRD_COLUMNS)].to_numpy(dtype=np.float64)


def tracking_error(gaps: Sequence[float] | Floats, *, rate_vol: float = 0.0095, correlation: float = 0.85) -> float:
    """The yearly return volatility that key-rate gaps, in years, cause when every key rate moves by `rate_vol` a year
    and any two move together with `correlation` to the power of their distance apart on the curve."""
    vector = np.asarray(gaps, dtype=np.float64)
    steps = np.abs(np.subtract.outer(np.arange(len(vector)), np.arange(len(vector))))
    covariance = rate_vol**2 * correlation**steps
    return float(np.sqrt(max(vector @ covariance @ vector, 0.0)))
