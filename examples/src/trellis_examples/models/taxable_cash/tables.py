"""What the cash investor reads and returns: the accounts and their holdings, its result rows, and its rules."""

from typing import Annotated

import trellis
from pydantic import Field
from trellis import Id, Row

from trellis_examples.compliance import Rule, RuleBook
from trellis_examples.datasets.fields import Usd, Weight, Yield
from trellis_examples.datasets.source import warehouse
from trellis_examples.datasets.taxables import Sector
from trellis_examples.datasets.trades import Trade
from trellis_examples.mandate import DTS_RATIO, DURATION_GAP, ISSUER_CAP, SECTOR_BAND
from trellis_examples.taxable import Holding


class CashAccount(Row):
    portfolio_id: Id
    benchmark_id: Id
    cash_usd: Annotated[Usd, Field(gt=0)]
    excluded_sector: Sector | None
    """A sector the client leaves out, by its own guidelines."""


PORTFOLIOS = warehouse("cash_portfolios", CashAccount, key=("portfolio_id",))
HOLDINGS = warehouse("cash_holdings", Holding, key=("portfolio_id", "bond_id"), per_portfolio=True)


class CashTrade(Trade):
    expected_return: Yield
    """A year's yield and roll-down, less expected credit loss, before the cost of buying."""
    roll_down: Yield
    weight: Weight
    """The purchase's share of the account."""


class Metrics(trellis.Metrics):
    account_usd: float
    invested_usd: float
    cash_left_usd: float
    purchase_yield: float
    """The yield of what is bought."""
    purchase_oas: float
    purchase_roll_down: float
    expected_return: float
    """What the purchases return over a year, after expected credit loss and the cost of buying."""
    cost_usd: float
    tracking_error: float
    """The yearly return volatility the account's key-rate gaps cause."""
    tracking_error_before: float
    duration: float
    duration_gap: float
    dts_ratio: float
    positions_bought: float


RULES = RuleBook(
    Rule("invested", "Cash put to work", "Cash", "%", "at_least", "The share of the account's cash that is invested."),
    DURATION_GAP,
    DTS_RATIO,
    ISSUER_CAP,
    SECTOR_BAND,
    Rule("exclusions", "Client exclusions", "Mandate", "count", "at_most", "Purchases in the sector the client leaves out, or of an issuer on the watchlist or worse."),
    Rule("min_lot", "Smallest purchase", "Trading", "$", "at_least", "No purchase is under the smallest round lot."),
)
