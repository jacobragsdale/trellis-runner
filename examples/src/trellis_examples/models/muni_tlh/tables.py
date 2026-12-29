"""What the harvester reads and returns: the clients, their lots and recent trades, its result rows, and its rules."""

from datetime import date
from typing import Annotated, Literal

import trellis
from pydantic import Field
from trellis import Id, Row

from trellis_examples.compliance import Rule, RuleBook
from trellis_examples.datasets.fields import Count, Side, Usd, Weight, Years, Yield
from trellis_examples.datasets.lots import TaxedClient, TaxLot
from trellis_examples.datasets.source import warehouse
from trellis_examples.datasets.trades import Trade
from trellis_examples.rows import choices

Term = Literal["Short", "Long"]
Action = Literal["Harvested", "Held at a gain", "Loss too small", "Wash sale", "No replacement", "Not worth it"]
ACTIONS: tuple[str, ...] = choices(Action)


class HarvestClient(TaxedClient):
    amt_sensitive: bool
    """The client pays the alternative minimum tax, so a replacement is never a private-activity bond."""


class RecentTrade(Row):
    """A trade of the last weeks, which the wash-sale rule looks back on."""

    portfolio_id: Id
    trade_id: Id
    bond_id: Id
    side: Side
    trade_date: date
    face_usd: Annotated[Usd, Field(gt=0)]
    realized_gain_usd: Usd


PORTFOLIOS = warehouse("tlh_portfolios", HarvestClient, key=("portfolio_id",))
LOTS = warehouse("tlh_lots", TaxLot, key=("portfolio_id", "lot_id"), per_portfolio=True)
TRADES = warehouse("tlh_trades", RecentTrade, key=("portfolio_id", "trade_id"), per_portfolio=True)


class HarvestTrade(Trade):
    pair_id: Id
    """The lot being harvested, which names both its sale and its replacement."""
    realized_gain_usd: Usd
    """The gain or loss the sale realizes; nothing for a purchase."""


class HarvestPair(Row):
    pair_id: Id
    sold_bond_id: Id
    bought_bond_id: Id
    term: Term
    loss_usd: Usd
    tax_benefit_usd: Usd
    """This pair's part of the tax the harvest saves, by its loss and the rate the loss offsets."""
    cost_usd: Usd
    """The bid-ask spread of both trades."""
    duration_change: Years
    ytw_change: Yield


class LotImpact(Row):
    lot_id: Id
    bond_id: Id
    term: Term
    held_days: Count
    market_value_usd: Usd
    unrealized_usd: Usd
    """What selling the lot now would realize, at the bid."""
    unrealized_pct: Weight
    action: Action


class Metrics(trellis.Metrics):
    tax_alpha_usd: float
    """The tax saved and the value of losses carried forward, less what the trades cost."""
    tax_saved_usd: float
    """This year's tax without the harvest, less this year's tax with it."""
    carried_value_usd: float
    """What the losses this year's gains cannot use are worth later."""
    cost_usd: float
    short_loss_usd: float
    long_loss_usd: float
    harvested_pct: float
    """The share of the account's harvestable losses that is taken."""
    turnover_pct: float
    alpha_bps: float
    """The tax alpha as a fraction of the account."""
    duration_change: float
    ytw_change: float
    pairs: float
    account_usd: float


RULES = RuleBook(
    Rule("wash_sale_back", "Bought in the last 30 days", "Tax", "count", "at_most", "Lots sold at a loss whose bond, or one much like it, the client bought in the last 30 days."),
    Rule("wash_sale_forward", "Replacement too alike", "Tax", "count", "at_most", "Replacements substantially identical to a bond sold at a loss, now or in the last 30 days."),
    Rule("de_minimis", "De minimis cushion", "Tax", "pts", "at_least", "The least any replacement is above the price where its discount would be taxed as income."),
    Rule("duration_drift", "Duration drift", "Curve", "yrs", "at_most", "How far the account's duration moves."),
    Rule("rating_drop", "Worst rating drop", "Credit", "count", "at_most", "The most notches any replacement is under the bond it replaces."),
    Rule("in_state_drop", "In-state share lost", "Mandate", "%", "at_most", "The share of the account that stops being exempt from the client's own state tax."),
    Rule("turnover", "Account sold", "Trading", "%", "at_most", "The share of the account the harvest sells."),
    Rule("worth_it", "Tax saved after costs", "Trading", "$", "at_least", "A harvest that saves less is not worth trading."),
)
