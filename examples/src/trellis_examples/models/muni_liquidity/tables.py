"""What the liquidator reads and returns: the clients and their lots, its result rows, and its rules."""

from typing import Annotated, Literal

import trellis
from pydantic import Field
from trellis import Id, Row

from trellis_examples.compliance import Rule, RuleBook
from trellis_examples.datasets.fields import Count, Usd, Weight
from trellis_examples.datasets.lots import TaxedClient, TaxLot
from trellis_examples.datasets.source import warehouse
from trellis_examples.datasets.trades import Trade
from trellis_examples.rows import choices

Term = Literal["Short", "Long"]
Outcome = Literal["Sold in full", "Sold in part", "Kept"]
OUTCOMES: tuple[str, ...] = choices(Outcome)


class WithdrawingClient(TaxedClient):
    cash_usd: Annotated[Usd, Field(ge=0)]
    withdrawal_usd: Annotated[Usd, Field(gt=0)]
    """The cash the client has asked for."""


PORTFOLIOS = warehouse("withdrawal_portfolios", WithdrawingClient, key=("portfolio_id",))
LOTS = warehouse("withdrawal_lots", TaxLot, key=("portfolio_id", "lot_id"), per_portfolio=True)


class LotSale(Trade):
    lot_id: Id
    term: Term
    realized_gain_usd: Usd


class LotLiquidation(Row):
    lot_id: Id
    bond_id: Id
    term: Term
    held_days: Count
    face_before_usd: Usd
    face_sold_usd: Usd
    face_left_usd: Usd
    gain_usd: Usd
    """What selling the whole lot would realize."""
    gain_pct: Weight
    outcome: Outcome


class RungImpact(Row):
    rung: Annotated[int, Field(ge=0, le=40)]
    """The year the bonds mature in, counted from the as-of date."""
    before_usd: Usd
    sold_usd: Usd
    after_usd: Usd


class Metrics(trellis.Metrics):
    withdrawal_usd: float
    needed_usd: float
    """What the sales must raise, after the cash the account already holds."""
    raised_usd: float
    overshoot_usd: float
    tax_usd: float
    """The tax this year's gains owe because of the sales; negative where their losses save some."""
    trading_cost_usd: float
    total_cost_bps: float
    """Tax and trading cost together, as a fraction of what was raised."""
    short_gain_usd: float
    long_gain_usd: float
    pro_rata_tax_usd: float
    """The tax had the same share of every lot been sold."""
    tax_avoided_usd: float
    """How much less tax this costs than selling a share of every lot."""
    rung_drift_pct: float
    duration_change: float
    lots_sold: float


RULES = RuleBook(
    Rule("cash_raised", "Cash raised", "Cash", "$", "at_least", "The withdrawal is met in full, with the cash already held above its reserve."),
    Rule("overshoot", "Cash over the target", "Cash", "$", "at_most", "What is sold beyond the target stays uninvested, so only a piece's rounding is allowed."),
    Rule("no_dust", "Smallest lot left", "Liquidity", "$", "at_least", "A lot sold in part keeps at least a round lot, since a smaller one trades at a poor price."),
    Rule("min_sale", "Smallest sale", "Trading", "$", "at_least", "No sale is under the smallest size a dealer bids well for."),
    Rule("cost", "Tax and trading cost", "Trading", "%", "at_most", "A withdrawal that costs more waits for a person to review it."),
    Rule("rung_drift", "Ladder drift", "Curve", "%", "at_most", "The share of the ladder that would have to move to restore its shape.", hard=False),
)
