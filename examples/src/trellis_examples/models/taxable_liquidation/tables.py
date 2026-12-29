"""What the liquidator reads and returns: the accounts and their holdings, its result rows, and its rules."""

from typing import Annotated, Literal

import trellis
from pydantic import Field
from trellis import Id, Row

from trellis_examples.compliance import Rule, RuleBook
from trellis_examples.datasets.fields import Count, Dts, Usd, Weight, Years
from trellis_examples.datasets.source import warehouse
from trellis_examples.datasets.trades import Trade
from trellis_examples.mandate import ISSUER_CAP
from trellis_examples.rows import choices
from trellis_examples.taxable import Holding

Urgency = Literal["Restricted", "Fallen angel", "Watchlist", "Over issuer cap"]
"""Why a bond is sold, most urgent first."""
URGENCIES: tuple[str, ...] = choices(Urgency)


class ExitAccount(Row):
    portfolio_id: Id
    benchmark_id: Id
    cash_usd: Annotated[Usd, Field(ge=0)]


PORTFOLIOS = warehouse("exit_portfolios", ExitAccount, key=("portfolio_id",))
HOLDINGS = warehouse("exit_holdings", Holding, key=("portfolio_id", "bond_id"), per_portfolio=True)


class ExitTrade(Trade):
    """A parent order: all of a bond the account sells, over as many days as `days`."""

    urgency: Urgency
    held_usd: Usd
    """The face the account holds before the exit."""
    first_day_usd: Usd
    """The face to sell on the first day, which is what goes to the desk now."""
    days: Count
    """How many days the exit trades on."""
    last_day: Count
    """The day it finishes."""
    impact_usd: Usd
    """What the sales are expected to move the price by, beyond the bid-ask spread."""


class ExitSlice(Row):
    """What is sold of one bond on one day."""

    bond_id: Id
    day: int
    """Trading days from today, which is day 1."""
    urgency: Urgency
    face_usd: Usd
    proceeds_usd: Usd
    """The cash raised, after the spread and the expected impact."""
    spread_cost_usd: Usd
    impact_usd: Usd
    participation: Weight
    """The sale's share of the bond's average daily volume."""


class ShockDay(Row):
    """The account's risk at the end of a day. Day 0 is before any sale."""

    day: int
    sold_usd: Usd
    """The market value sold that day."""
    left_usd: Usd
    """The market value still to sell."""
    dts: Dts
    spread_duration: Years
    duration: Years
    cash_weight: Weight


class Metrics(trellis.Metrics):
    account_usd: float
    exit_usd: float
    """The market value to sell."""
    proceeds_usd: float
    spread_cost_usd: float
    impact_usd: float
    cost_pct: float
    """The spread and the impact, as a share of what is sold."""
    average_day: float
    """The day the average dollar is sold on."""
    last_day: float
    first_day_usd: float
    """The market value sold on the first day."""
    dts_before: float
    dts_after: float
    spread_duration_before: float
    spread_duration_after: float
    worst_dts_drop: float
    """The largest day's fall in duration times spread, as a share of where it began."""
    peak_participation: float
    exits: float


RULES = RuleBook(
    Rule("restricted_left", "Restricted bonds left", "Mandate", "$", "at_most", "Every bond of a restricted issuer must be sold by its deadline."),
    Rule(
        "late", "Other exits past their deadline", "Mandate", "$", "at_most", "Fallen angels, watchlist names and excess over the issuer cap must be sold by their own deadlines."
    ),
    ISSUER_CAP,
    Rule("participation", "Largest share of a day's volume", "Liquidity", "%", "at_most", "No sale may be more of a bond's average daily volume."),
    Rule("daily_sales", "Most sold in a day", "Liquidity", "%", "at_most", "The largest day's sales, as a share of the account."),
    Rule("dts_drop", "Most credit risk shed in a day", "Curve", "%", "at_most", "The largest day's fall in duration times spread, as a share of where the account began."),
    Rule("cost", "Cost of the exits", "Trading", "%", "at_most", "The bid-ask spread and the market impact, as a share of what is sold."),
    Rule("min_piece", "Smallest piece", "Trading", "$", "at_least", "No day's sale, and no position left, is under a piece dealers will bid on."),
)
