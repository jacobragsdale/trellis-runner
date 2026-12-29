"""Bond arithmetic for the synthetic market: prices off a curve and a spread, and yields, durations, key rates and
roll-down off the prices, so every number of a bond agrees with the others."""

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import brentq

from trellis_examples.market.curves import AS_OF, TREASURY
from trellis_examples.quant.curves import Curve
from trellis_examples.quant.keyrates import KEY_YEARS

type Floats = NDArray[np.float64]
type Pricer = Callable[[Curve], float]
"""A bond's full price on a curve, which its durations come from."""

BUMP = 0.0010


def years_between(start: date, end: date) -> float:
    return (end - start).days / 365.25


def accrued(coupon: float, years: float) -> float:
    """Interest earned since the last semiannual coupon, per 100 face."""
    to_next = math.fmod(years, 0.5) or 0.5
    return 100.0 * coupon * (0.5 - to_next)


def bullet(coupon: float, years: float, *, redemption: float = 100.0) -> tuple[Floats, Floats]:
    """When a bond pays, in years, and what, per 100 face."""
    first = math.fmod(years, 0.5) or 0.5
    times = np.arange(first, years + 1e-6, 0.5)
    flows = np.full(len(times), 50.0 * coupon)
    flows[-1] += redemption
    return times, flows


def present_value(curve: Curve, times: Floats, flows: Floats, spread: float = 0.0) -> float:
    return float(flows @ curve.discount(times, spread))


def yield_of(clean: float, coupon: float, years: float, *, redemption: float = 100.0) -> float:
    """The semiannual yield that a clean price earns to a date."""
    times, flows = bullet(coupon, years, redemption=redemption)
    full = clean + accrued(coupon, years)
    return float(brentq(lambda rate: float(flows @ (1.0 + rate / 2.0) ** (-2.0 * times)) - full, -0.05, 1.5, xtol=1e-10))


@dataclass(frozen=True)
class Risk:
    duration: float
    krd: tuple[float, ...]


def risk(price: Pricer, curve: Curve) -> Risk:
    """Effective duration, and its split across the key rates, by moving the curve both ways."""
    base = price(curve)
    keys = tuple((price(curve.moved_at(key, -BUMP)) - price(curve.moved_at(key, BUMP))) / (2.0 * BUMP * base) for key in range(len(KEY_YEARS)))
    return Risk(duration=sum(keys), krd=keys)


def callable_price(curve: Curve, coupon: float, years: float, spread: float, call: tuple[float, float] | None) -> float:
    """The full price of a bond its issuer may redeem at `call`, its date in years and its price. It is a little under
    the lower of its price to the call and to maturity, the more so the closer the two are, which is what the option is
    worth to the issuer; so its duration moves smoothly from one to the other as yields rise."""
    held = present_value(curve, *bullet(coupon, years), spread)
    if call is None:
        return held
    when, redemption = call
    called = present_value(curve, *bullet(coupon, when, redemption=redemption), spread)
    width = 0.55 * math.sqrt(max(years - when, 0.0))
    return -width * float(np.logaddexp(-called / width, -held / width)) if width else min(held, called)


def mortgage_flows(coupon: float, years: float, curve: Curve) -> tuple[Floats, Floats]:
    """A pool's monthly payments per 100 face. Borrowers prepay faster the further mortgage rates are under their own,
    along an S-curve, which is what gives a premium pool its negative convexity."""
    months = np.arange(1, round(years * 12) + 1)
    note = coupon + 0.0055
    market = float(curve.at(10.0)) + 0.0215
    cpr = 0.06 + 0.30 / (1.0 + math.exp(-(note - market - 0.0060) / 0.0090))
    season = np.minimum((months + 14) / 30.0, 1.0)
    paid = 1.0 - (1.0 - cpr * season) ** (1.0 / 12.0)
    left = 1.0
    balance = 100.0
    flows = np.empty(len(months))
    for place, share in enumerate(paid):
        periods = len(months) - place
        scheduled = balance * (note / 12.0) / ((1.0 + note / 12.0) ** periods - 1.0)
        prepaid = (balance - scheduled) * share
        flows[place] = balance * coupon / 12.0 + scheduled + prepaid
        balance -= scheduled + prepaid
        left = balance
    flows[-1] += left
    return months / 12.0, flows


def roll_down(coupon: float, years: float, spread: float, curve: Curve = TREASURY) -> float:
    """What a bond gains in price over a year from the curve's slope alone: its clean price with a year less to run on
    today's curve, over what its forward yield would make it."""
    if years <= 1.05:
        return 0.0
    now = float(curve.at(years))
    later = float(curve.at(years - 1.0))
    times, flows = bullet(coupon, years - 1.0)
    at_same = float(flows @ (1.0 + (now + spread) / 2.0) ** (-2.0 * times))
    at_later = float(flows @ (1.0 + (later + spread) / 2.0) ** (-2.0 * times))
    return at_later / at_same - 1.0


def add_years(years: float) -> date:
    """The date a number of years after the as-of date."""
    return date.fromordinal(AS_OF.toordinal() + round(years * 365.25))
