"""What the new-money model reads and returns: the insurers and what they hold, its result rows, and its rules."""

from typing import Annotated

import trellis
from pydantic import Field

from trellis_examples.compliance import Rule, RuleBook
from trellis_examples.datasets.fields import Usd, Weight, Yield
from trellis_examples.datasets.source import warehouse
from trellis_examples.datasets.trades import Trade
from trellis_examples.insurance import C1_BUDGET, DURATION_BAND, BookHolding, GeneralAccount, PolicyCashflow
from trellis_examples.quant.ratings import Naic


class InflowAccount(GeneralAccount):
    premium_usd: Annotated[Usd, Field(gt=0)]
    """New premium to invest."""


PORTFOLIOS = warehouse("inflow_accounts", InflowAccount, key=("portfolio_id",))
HOLDINGS = warehouse("inflow_holdings", BookHolding, key=("portfolio_id", "bond_id"), per_portfolio=True)
POLICIES = warehouse("inflow_policies", PolicyCashflow, key=("portfolio_id", "year"), per_portfolio=True)


class NewMoneyTrade(Trade):
    book_yield: Yield
    """The yield the purchase locks in at its cost, which it earns until it matures."""
    naic: Naic
    c1_charge_usd: Usd
    """The C-1 capital, before tax, the purchase uses."""
    capital_adjusted_yield: Yield
    """The book yield less expected loss and what the capital it uses costs. The model buys the highest."""
    return_on_capital: Weight | None
    """The spread over the crediting rate, less expected loss, for each dollar of capital held. None where the bond
    needs no capital."""
    weight: Weight
    """The purchase's share of the premium."""


class Metrics(trellis.Metrics):
    premium_usd: float
    invested_usd: float
    book_yield: float
    """The book yield of what is bought."""
    spread_over_crediting: float
    capital_adjusted_yield: float
    """The book yield less expected loss and the cost of capital."""
    expected_loss: float
    new_c1_usd: float
    new_c1_pct: float
    """The average C-1 charge of what is bought."""
    return_on_capital: float
    """The spread over the crediting rate, less expected loss, for each dollar of capital the purchases need."""
    naic2_pct: float
    account_book_usd: float
    account_yield_before: float
    account_yield: float
    c1_budget_used: float
    """The share of the account's C-1 budget in use after the purchases."""
    surplus_to_c1: float
    """Capital and surplus, as a multiple of the account's C-1 charge."""
    duration_gap_before: float
    duration_gap: float
    purchases: float


RULES = RuleBook(
    Rule("invested", "Premium put to work", "Cash", "%", "at_least", "The share of the premium that is invested."),
    Rule("spread", "Spread over crediting rate", "Mandate", "bp", "at_least", "The new money's book yield, less what policyholders are credited."),
    Rule("new_c1", "C-1 charge on new money", "Capital", "%", "at_most", "The average pre-tax NAIC C-1 factor of what is bought."),
    C1_BUDGET,
    Rule("naic2", "NAIC 2", "Credit", "%", "at_most", "BBB bonds, as a share of the premium."),
    Rule("issuer_cap", "Largest issuer", "Concentration", "%", "at_most", "The largest corporate issuer's share of the premium."),
    Rule("sector_cap", "Largest sector", "Concentration", "%", "at_most", "The largest corporate sector's share, or that of mortgages."),
    DURATION_BAND,
    Rule("min_piece", "Smallest purchase", "Trading", "$", "at_least", "No purchase is under the smallest piece."),
)
