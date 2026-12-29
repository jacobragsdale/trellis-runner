"""A zero curve, and the moves of it that measure risk: a parallel one, and one at each key rate."""

from dataclasses import dataclass, replace
from typing import Self

import numpy as np
from numpy.typing import NDArray

from trellis_examples.quant.keyrates import KEY_YEARS

type Floats = NDArray[np.float64]


@dataclass(frozen=True)
class Curve:
    years: tuple[float, ...]
    rates: tuple[float, ...]
    bump: float = 0.0
    """A parallel move."""
    key_bumps: tuple[float, ...] = (0.0,) * len(KEY_YEARS)
    """A move at each key rate, falling to nothing at its neighbours, so all five by the same amount are a parallel move."""

    def at(self, years: Floats | float) -> Floats:
        """The semiannual zero rate for a time in years."""
        when = np.asarray(years, dtype=np.float64)
        return np.interp(when, self.years, self.rates) + self.bump + np.interp(when, KEY_YEARS, self.key_bumps)

    def discount(self, years: Floats, spread: float = 0.0) -> Floats:
        return (1.0 + (self.at(years) + spread) / 2.0) ** (-2.0 * years)

    def moved(self, by: float) -> Self:
        return replace(self, bump=self.bump + by)

    def moved_at(self, key: int, by: float) -> Self:
        return replace(self, key_bumps=tuple(old + (by if place == key else 0.0) for place, old in enumerate(self.key_bumps)))
