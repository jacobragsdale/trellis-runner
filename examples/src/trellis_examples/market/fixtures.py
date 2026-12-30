"""Each model's fixture, as the frames of its datasets."""

from collections.abc import Callable, Mapping
from datetime import date, timedelta

import numpy as np
import pandas as pd

from trellis_examples.market.curves import AS_OF
from trellis_examples.market.institutional import mandates, pension_plans
from trellis_examples.market.insurers import inflow_accounts, rebalance_accounts
from trellis_examples.market.muni_accounts import harvest_accounts, ladder_portfolios, withdrawal_accounts
from trellis_examples.market.munis import muni_universe
from trellis_examples.market.taxable_accounts import cash_accounts, drifted_accounts, leaving_accounts

type Frames = Mapping[str, pd.DataFrame]


def _muni_ladder() -> Frames:
    return {"portfolios": ladder_portfolios(), "muni_universe": muni_universe()}


def _muni_tlh() -> Frames:
    return {**harvest_accounts(), "muni_universe": muni_universe()}


def _muni_liquidity() -> Frames:
    return {**withdrawal_accounts(), "muni_universe": muni_universe()}


FIXTURES: dict[str, Callable[[], Frames]] = {
    "muni_ladder": _muni_ladder,
    "muni_tlh": _muni_tlh,
    "muni_liquidity": _muni_liquidity,
    "taxable_cash": cash_accounts,
    "taxable_rebalance": drifted_accounts,
    "taxable_liquidation": leaving_accounts,
    "inst_allocator": mandates,
    "inst_ldi": pension_plans,
    "ins_new_money": inflow_accounts,
    "ins_alm_rebal": rebalance_accounts,
}
"""By model id."""


def _inflow_days() -> Mapping[date, Frames]:
    """Four earlier days for a release check to replay: the same insurers, with other premiums to invest and other bonds
    on offer."""
    rng = np.random.default_rng(2_008)
    base = inflow_accounts()
    accounts, universe = base["inflow_accounts"], base["taxable_universe"]
    days: dict[date, Frames] = {}
    for back in (4, 3, 2, 1):
        premium = (accounts["premium_usd"] * rng.uniform(0.75, 1.1, len(accounts))).round(-6)
        offered = (universe["inventory_usd"] * rng.uniform(0.7, 1.25, len(universe))).round(-5)
        days[AS_OF - timedelta(days=back)] = {"inflow_accounts": accounts.assign(premium_usd=premium), "taxable_universe": universe.assign(inventory_usd=offered)}
    return days


DAYS: dict[str, Callable[[], Mapping[date, Frames]]] = {"ins_new_money": _inflow_days}
"""By model id, the frames that differ from its fixture on earlier days. Most models have the fixture's day alone."""
