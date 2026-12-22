"""Muni income tax and capital gains tax: the rate a muni escapes, the de minimis line, and the netting of gains."""

import math

NIIT = 0.038
"""The net investment income tax, which muni interest escapes and gains do not."""
FEDERAL_LT_RATE = 0.20
WASH_SALE_DAYS = 30
LONG_TERM_DAYS = 365
"""A lot held for more days than this is long-term."""


def combined_rate(federal: float, state: float, *, in_state: bool, niit: float = NIIT) -> float:
    """The rate a taxable bond's income would bear, and an in-state muni's does not. An out-of-state muni still bears the
    state's tax, so the state's part is left out. State tax is taken as not deducted federally, as for a client over the
    SALT cap."""
    return federal + niit + (state if in_state else 0.0)


def de_minimis_price(years_to_maturity: float) -> float:
    """The price below which a par bond's market discount is taxed as ordinary income (IRC s.1278): a quarter point
    under par for each full year left."""
    return 100.0 - 0.25 * math.floor(years_to_maturity)


def gains_tax(short: float, long: float, *, short_rate: float, long_rate: float) -> float:
    """The tax on a year's short- and long-term gains, each net of its own losses, after a loss in one has offset a gain
    in the other. A net loss bears no tax; it carries forward."""
    if short >= 0 and long >= 0:
        return short * short_rate + long * long_rate
    net = short + long
    if net <= 0:
        return 0.0
    return net * (short_rate if short > 0 else long_rate)


ORDINARY_OFFSET = 3_000.0
"""The most of a net loss that offsets other income in a year."""


def opening_gains(short: float, long: float, carried: float) -> tuple[float, float]:
    """The year's gains once losses carried in have offset them, the long-term first."""
    used = min(max(long, 0.0), carried)
    return short - min(max(short, 0.0), carried - used), long - used


def loss_value(short: float, long: float, *, long_rate: float, income_rate: float, carry_value: float) -> float:
    """What a year's net loss is worth beyond the gains it offsets: up to $3,000 against other income now, and the rest
    carried forward, worth `carry_value` of what it would save at the long-term rate."""
    left = max(-(short + long), 0.0)
    now = min(left, ORDINARY_OFFSET)
    return now * income_rate + (left - now) * long_rate * carry_value
