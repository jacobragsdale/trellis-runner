"""What the allocator reads and returns: the mandates, their holdings and the dealers' offers, its result rows, and its
rules."""

from typing import Annotated

import trellis
from pydantic import Field
from trellis import Id, Row

from trellis_examples.compliance import Rule, RuleBook
from trellis_examples.datasets.fields import Name, Spread, Usd, Weight, Yield
from trellis_examples.datasets.source import warehouse
from trellis_examples.datasets.trades import Trade
from trellis_examples.mandate import DTS_RATIO, DURATION_GAP, ISSUER_CAP, SECTOR_BAND
from trellis_examples.taxable import Holding


class MandateAccount(Row):
    portfolio_id: Id
    mandate_name: Name
    benchmark_id: Id
    cash_usd: Annotated[Usd, Field(ge=0)]
    priority: Annotated[int, Field(ge=1, le=9)]
    """The wave it buys in. Accounts of one wave share what is offered; a later wave takes what they leave."""
    max_high_yield: Annotated[Weight, Field(ge=0, le=1)]


class DealerOffer(Row):
    """What dealers show of a bond, for every account of the run together."""

    bond_id: Id
    offered_usd: Annotated[Usd, Field(gt=0)]
    concession_bps: Annotated[Spread, Field(ge=0)]
    """How much under the usual offer it is shown, as a fraction of price."""


PORTFOLIOS = warehouse("inst_mandates", MandateAccount, key=("portfolio_id",))
HOLDINGS = warehouse("inst_holdings", Holding, key=("portfolio_id", "bond_id"), per_portfolio=True)
OFFERS = warehouse("dealer_offers", DealerOffer, key=("bond_id",))


class AllocationTrade(Trade):
    expected_return: Yield
    """A year's yield and roll-down, less expected credit loss."""
    concession_bps: Spread
    weight_change: Weight
    wave: int


class InventoryFill(Row):
    """What an account asked for and got of one offer, and what its wave found and left."""

    bond_id: Id
    wave: int
    before_usd: Usd
    """The face still offered when the account's wave began."""
    asked_usd: Usd
    """What the account would buy with the whole offer to itself."""
    taken_usd: Usd
    after_usd: Usd
    """The face left for the next wave: what its accepted accounts did not take."""


class Metrics(trellis.Metrics):
    account_usd: float
    wave: float
    """The wave the account bought in."""
    asked_usd: float
    """What it would buy with the offers to itself."""
    bought_usd: float
    sold_usd: float
    turnover_pct: float
    fill_ratio: float
    """The share of what it asked for that it got. A bond bought in place of another does not count."""
    return_before: float
    return_after: float
    net_gain_bps: float
    """The first year's return gained, less the cost of trading."""
    cost_usd: float
    tracking_error_before: float
    tracking_error: float
    dts_ratio_before: float
    dts_ratio: float
    duration_gap: float


RULES = RuleBook(
    DURATION_GAP,
    DTS_RATIO,
    Rule(
        "dts_floor", "Least credit risk to benchmark", "Credit", "x", "at_least", "An account that comes too late for credit falls short of its benchmark's duration times spread."
    ),
    ISSUER_CAP,
    SECTOR_BAND,
    Rule("high_yield", "High yield", "Credit", "%", "at_most", "The most high yield the mandate allows."),
    Rule("turnover", "Turnover", "Trading", "%", "at_most", "What is sold, as a share of the account."),
    Rule("cash", "Cash left", "Cash", "%", "at_most", "The share of the account left in cash."),
    Rule("inventory", "Largest share of an offer taken", "Inventory", "%", "at_most", "No account may take more of an offer than was left when its wave began."),
)
