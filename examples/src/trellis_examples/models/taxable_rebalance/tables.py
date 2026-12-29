"""What the rebalancer reads and returns: the accounts and their holdings, its result rows, and its rules."""

from typing import Annotated

import trellis
from pydantic import Field
from trellis import Id, Row

from trellis_examples.compliance import Rule, RuleBook
from trellis_examples.datasets.fields import Usd, Weight, Yield
from trellis_examples.datasets.source import warehouse
from trellis_examples.datasets.trades import Trade
from trellis_examples.mandate import DTS_RATIO, DURATION_GAP, ISSUER_CAP, SECTOR_BAND
from trellis_examples.taxable import Holding


class DriftedAccount(Row):
    portfolio_id: Id
    benchmark_id: Id
    cash_usd: Annotated[Usd, Field(ge=0)]


PORTFOLIOS = warehouse("rebalance_portfolios", DriftedAccount, key=("portfolio_id",))
HOLDINGS = warehouse("rebalance_holdings", Holding, key=("portfolio_id", "bond_id"), per_portfolio=True)


class RebalanceTrade(Trade):
    expected_return: Yield
    """A year's yield and roll-down, less expected credit loss."""
    roll_down: Yield
    weight_change: Weight
    """What the trade adds to, or takes from, the bond's share of the account."""


class PositionAfter(Row):
    """A bond the account holds before or after the rebalance."""

    bond_id: Id
    before_usd: Usd
    after_usd: Usd


class Metrics(trellis.Metrics):
    account_usd: float
    return_before: float
    """The account's expected return over a year before the trades."""
    return_after: float
    yield_change: float
    roll_change: float
    loss_change: float
    """The change in expected credit loss."""
    cost_bps: float
    """What the trades cost, as a fraction of the account."""
    cost_usd: float
    net_gain_bps: float
    """The first year's return gained, less the cost."""
    improvement_bps: float
    """The net gain, and the curve gap closed at its charge: what the rebalance is worth to the model."""
    turnover_pct: float
    tracking_error_before: float
    tracking_error: float
    duration_gap: float
    dts_ratio_before: float
    dts_ratio: float
    trades: float


RULES = RuleBook(
    DURATION_GAP,
    DTS_RATIO,
    Rule("dts_floor", "Least credit risk to benchmark", "Credit", "x", "at_least", "The portfolio's duration times spread may not fall far under its benchmark's either."),
    ISSUER_CAP,
    SECTOR_BAND,
    Rule("turnover", "Turnover", "Trading", "%", "at_most", "What is sold, as a share of the account."),
    Rule("cash", "Cash left", "Cash", "%", "at_most", "The share of the account left in cash."),
    Rule("worth_it", "Gain after costs", "Trading", "bp", "at_least", "A rebalance that adds less is left alone, unless the account began outside a limit."),
    Rule("no_dust", "Smallest position traded or left", "Liquidity", "$", "at_least", "No trade, and no position a sale leaves, is under a round lot."),
)
