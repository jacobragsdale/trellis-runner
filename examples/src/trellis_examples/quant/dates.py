"""Days and years between the run's date and a column of dates."""

from datetime import date

import numpy as np
import pandas as pd
from numpy.typing import NDArray


def days_since(dates: pd.Series, today: date | None) -> NDArray[np.int64]:
    if today is None:
        msg = "the model needs the run's as-of date"
        raise ValueError(msg)
    return (pd.Timestamp(today) - pd.to_datetime(dates)).dt.days.to_numpy().astype(np.int64)


def years_until(dates: pd.Series, today: date | None) -> NDArray[np.float64]:
    return -days_since(dates, today) / 365.25
