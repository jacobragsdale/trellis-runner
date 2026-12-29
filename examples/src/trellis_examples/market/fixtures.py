"""Each model's fixture, as the frames of its datasets."""

from collections.abc import Callable, Mapping

import pandas as pd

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
