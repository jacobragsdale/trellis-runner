"""What the rebalancer reads and returns: the insurers, their bonds at amortized cost and their budgets, its result
rows, and its rules."""

from typing import Annotated, Literal

import trellis
from pydantic import Field
from trellis import Id, Row

from trellis_examples.compliance import Rule, RuleBook
from trellis_examples.datasets.fields import Price, Usd, Years, Yield
from trellis_examples.datasets.source import warehouse
from trellis_examples.datasets.trades import Trade
from trellis_examples.insurance import C1_BUDGET, DURATION_BAND, BookHolding, GeneralAccount, PolicyCashflow
from trellis_examples.quant.ratings import Naic
from trellis_examples.rows import choices

Reserve = Literal["IMR", "AVR"]
RESERVES: tuple[str, ...] = choices(Reserve)


class BudgetedAccount(GeneralAccount):
    cash_usd: Annotated[Usd, Field(ge=0)]
    imr_balance_usd: Usd
    """The interest maintenance reserve now. Below zero, it is an asset the insurer may count only in part."""
    imr_loss_budget_usd: Annotated[Usd, Field(ge=0)]
    """The most interest-related loss, net of gains, the account may realize."""
    avr_loss_budget_usd: Annotated[Usd, Field(ge=0)]
    """The most credit-related loss, net of gains, the account may realize."""
    gain_budget_usd: Annotated[Usd, Field(ge=0)]
    """The most gain, net of losses, the account may realize in both reserves together."""


PORTFOLIOS = warehouse("alm_accounts", BudgetedAccount, key=("portfolio_id",))
HOLDINGS = warehouse("alm_holdings", BookHolding, key=("portfolio_id", "bond_id"), per_portfolio=True)
POLICIES = warehouse("alm_policies", PolicyCashflow, key=("portfolio_id", "year"), per_portfolio=True)


class RebalanceTrade(Trade):
    book_yield: Yield
    """The yield a purchase locks in, or that a sale gives up."""
    naic: Naic
    realized_gain_usd: Usd
    """What a sale realizes over amortized cost; nothing for a purchase."""
    income_change_usd: Usd
    """What the trade adds to a year's statutory income, with the reserve's release."""
    c1_change_usd: Usd


class StatutoryImpact(Row):
    """What one sale does to the statutory accounts."""

    bond_id: Id
    reserve: Reserve
    """Where the gain or loss goes: the IMR for one from interest rates, the AVR for one from credit."""
    purchase_naic: Naic
    naic: Naic
    book_price: Price
    sale_price: Price
    book_usd: Usd
    proceeds_usd: Usd
    realized_gain_usd: Usd
    release_years: Years
    """The years over which the IMR returns the gain or loss to income: what the bond had left. None for the AVR."""
    yearly_release_usd: Usd
    """What the IMR adds to, or takes from, each year's income."""
    c1_released_usd: Usd


class Metrics(trellis.Metrics):
    book_usd: float
    """The account's bonds at amortized cost, after the trades."""
    book_yield_before: float
    book_yield: float
    income_change_usd: float
    """What the trades add to a year's statutory income: yield bought less yield sold, and the IMR's release."""
    net_benefit_usd: float
    """The change in income, less that in expected loss and in the cost of capital."""
    imr_change_usd: float
    """Interest-related gains less losses, which the IMR takes."""
    avr_change_usd: float
    """Credit-related gains less losses, which the AVR takes."""
    imr_budget_used: float
    avr_budget_used: float
    imr_to_surplus: float
    """The IMR after the trades, as a share of surplus. Below zero, it is an asset the insurer may count only in part."""
    c1_before_usd: float
    c1_after_usd: float
    c1_budget_used: float
    duration_gap_before: float
    duration_gap: float
    surplus_at_risk_before: float
    surplus_at_risk: float
    """What a 100 basis point parallel move costs, as a share of surplus."""
    naic2_pct: float
    turnover_pct: float
    cost_usd: float


RULES = RuleBook(
    Rule(
        "imr_loss",
        "Interest-related loss",
        "Capital",
        "$",
        "at_most",
        "Realized losses from rates, net of gains. They go to the IMR and come back through income over the bonds' lives.",
    ),
    Rule("avr_loss", "Credit-related loss", "Capital", "$", "at_most", "Realized losses on bonds whose credit has fallen, net of gains. They go to the AVR and take from surplus."),
    Rule("gains", "Net gains", "Capital", "$", "at_most", "Realized gains, net of losses, in both reserves."),
    Rule("negative_imr", "Negative IMR", "Capital", "%", "at_most", "The reserve's shortfall after the trades, as a share of surplus. Only so much may be counted as an asset."),
    C1_BUDGET,
    Rule("c1_release", "C-1 capital released", "Capital", "%", "at_least", "When de-risking, the least of the C-1 charge the sales must free."),
    DURATION_BAND,
    Rule("naic2", "NAIC 2", "Credit", "%", "at_most", "BBB bonds, as a share of the account at book value."),
    Rule("below_ig", "Below investment grade", "Credit", "%", "at_most", "NAIC 3 to 6, as a share of the account at book value."),
    Rule("issuer_cap", "Largest issuer", "Concentration", "%", "at_most", "The largest corporate issuer's share of the account at book value."),
    Rule("turnover", "Turnover", "Trading", "%", "at_most", "What is sold, as a share of the account."),
    Rule("cash", "Cash left", "Cash", "%", "at_most", "The share of the account left in cash. Sales alone may leave more."),
)
