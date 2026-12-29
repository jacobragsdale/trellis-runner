"""What the ladder builder reads and returns: the clients, the rows of its result tables, and the rules it checks."""

from typing import Annotated, Literal

import trellis
from pydantic import Field
from trellis import Id, Row

from trellis_examples.compliance import Rule, RuleBook
from trellis_examples.datasets.fields import Usd, Yield
from trellis_examples.datasets.munis import State
from trellis_examples.datasets.source import warehouse
from trellis_examples.datasets.trades import Trade
from trellis_examples.rows import choices

Mandate = Literal["CA", "NY", "NJ", "MA", "IL", "VA", "CO", "WA", "TX", "FL", "National"]
MANDATES: tuple[str, ...] = choices(Mandate)
Rung = Annotated[int, Field(ge=1, le=30)]


class LadderClient(Row):
    """A client account with cash to ladder."""

    portfolio_id: Id
    home_state: State
    """Where the client pays state tax."""
    mandate: Mandate
    """The state whose exemption the client wants most of, or `National` for a ladder spread across states."""
    federal_rate: Annotated[Yield, Field(ge=0, le=0.5)]
    niit_rate: Annotated[Yield, Field(ge=0, le=0.1)]
    state_rate: Annotated[Yield, Field(ge=0, le=0.2)]
    amt_sensitive: bool
    """The client pays the alternative minimum tax, so is never given a private-activity bond."""
    cash_usd: Annotated[Usd, Field(gt=0)]
    first_rung: Rung
    """The first rung, in years from the as-of date."""
    last_rung: Rung


PORTFOLIOS = warehouse("portfolios", LadderClient, key=("portfolio_id",))


class LadderTrade(Trade):
    rung: Rung
    tey: Yield
    """The bond's tax-equivalent yield to this client."""


class LadderRung(Row):
    rung: Rung
    target_usd: Usd
    filled_usd: Usd


class Metrics(trellis.Metrics):
    invested_usd: float
    """What the purchases cost, with accrued interest."""
    cash_left_usd: float
    invested_pct: float
    tey: float
    """The ladder's tax-equivalent yield, weighted by market value."""
    ytw: float
    effective_duration: float
    in_state_pct: float
    """The share whose interest the client's own state exempts."""
    max_rung_drift_pct: float
    """How far the worst rung is from an equal share."""
    positions: float
    annual_income_usd: float
    """A year of tax-exempt coupons."""


RULES = RuleBook(
    Rule("issuer_cap", "Largest issuer", "Concentration", "%", "at_most", "The largest obligor's share of the account."),
    Rule("state_cap", "Largest other state", "Concentration", "%", "at_most", "The largest share in one state, leaving out the mandate's own."),
    Rule("amt_cap", "AMT bonds", "Tax", "%", "at_most", "Private-activity bonds' share: none for a client who pays the AMT."),
    Rule("de_minimis", "De minimis cushion", "Tax", "pts", "at_least", "The least any purchase is above the price where its discount would be taxed as income."),
    Rule("rung_balance", "Rung balance", "Curve", "%", "at_most", "How far the worst rung is from an equal share, as a part of that share."),
    Rule("invested", "Cash put to work", "Cash", "%", "at_least", "The share of the account's cash that whole lots could use."),
    Rule("min_tey", "Tax-equivalent yield", "Mandate", "%", "at_least", "The ladder's average tax-equivalent yield to this client."),
)
