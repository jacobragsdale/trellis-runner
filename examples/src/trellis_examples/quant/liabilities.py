"""What a stream of promised payments is worth, and how its worth moves with rates."""

from dataclasses import dataclass
from typing import Self

import numpy as np
from numpy.typing import NDArray

from trellis_examples.quant.curves import Curve
from trellis_examples.quant.keyrates import KEY_RATES

type Floats = NDArray[np.float64]

BUMP = 1e-4


@dataclass(frozen=True)
class Liability:
    """The present value of yearly payments, and its duration, in years, in all and at each key rate."""

    value: float
    duration: float
    krd: Floats

    @classmethod
    def of(cls, years: Floats, payments: Floats, curve: Curve) -> Self:
        """Payments due through each year, valued at its middle."""
        when = years - 0.5

        def value(at: Curve) -> float:
            return float(payments @ at.discount(when))

        now = value(curve)
        krd = np.array([(value(curve.moved_at(key, -BUMP)) - value(curve.moved_at(key, BUMP))) / (2 * BUMP * now) for key in range(len(KEY_RATES))])
        return cls(value=now, duration=(value(curve.moved(-BUMP)) - value(curve.moved(BUMP))) / (2 * BUMP * now), krd=krd)


def glide(funded: float, *, begins: float, ends: float, least: float, most: float) -> float:
    """The hedge ratio a glide path sets at a funded status: `least` up to `begins`, `most` from `ends`, and a straight
    line between."""
    along = min(max((funded - begins) / (ends - begins), 0.0), 1.0)
    return least + along * (most - least)


def yearly_cash(coupons: Floats, maturities: Floats, horizon: int) -> Floats:
    """The cash a dollar of face of each bond pays in each year to `horizon`: a row per bond, and a column per year.
    Coupons come twice a year, counted back from maturity."""
    paid = np.zeros((len(coupons), horizon))
    for bond, (coupon, years) in enumerate(zip(coupons, maturities, strict=True)):
        times = np.arange(float(years), 0.0, -0.5)
        year = np.minimum(np.ceil(times).astype(np.int64), horizon) - 1
        due = times <= horizon
        np.add.at(paid[bond], year[due], coupon / 2.0)
        if years <= horizon:
            paid[bond, year[0]] += 1.0
    return paid
