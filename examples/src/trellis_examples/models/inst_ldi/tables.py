"""What the hedger reads and returns: the plans, their bonds and their benefits, its result rows, and its rules."""

from typing import Annotated

import trellis
from pydantic import Field
from trellis import Id, Row

from trellis_examples.compliance import Rule, RuleBook
from trellis_examples.datasets.fields import Name, Usd, Weight, Yield
from trellis_examples.datasets.source import warehouse
from trellis_examples.datasets.trades import Trade
from trellis_examples.mandate import ISSUER_CAP
from trellis_examples.quant.keyrates import KeyRate
from trellis_examples.taxable import Holding


class PensionPlan(Row):
    portfolio_id: Id
    plan_name: Name
    growth_assets_usd: Annotated[Usd, Field(ge=0)]
    """Equities and other assets held for growth. They count toward the funded status, and hedge nothing."""
    cash_usd: Annotated[Usd, Field(ge=0)]


class Benefit(Row):
    """What a plan expects to pay its members in one year."""

    portfolio_id: Id
    year: Annotated[int, Field(ge=1, le=100)]
    benefit_usd: Annotated[Usd, Field(gt=0)]


PORTFOLIOS = warehouse("pension_plans", PensionPlan, key=("portfolio_id",))
HOLDINGS = warehouse("ldi_holdings", Holding, key=("portfolio_id", "bond_id"), per_portfolio=True)
BENEFITS = warehouse("liability_cashflows", Benefit, key=("portfolio_id", "year"), per_portfolio=True)


class HedgeTrade(Trade):
    dv01_usd: Usd
    """What the trade adds to the plan's dollar duration: dollars per basis point."""
    expected_return: Yield
    weight_change: Weight
    """What the trade adds to, or takes from, the bond's share of the matching portfolio."""


class LiabilityKrd(Row):
    """Dollar duration at one key rate: dollars per basis point."""

    tenor: KeyRate
    liability_usd: Usd
    target_usd: Usd
    """The liability's, times the hedge ratio the glide path sets."""
    before_usd: Usd
    after_usd: Usd


class CashflowYear(Row):
    year: int
    benefit_usd: Usd
    before_usd: Usd
    """What the bonds held before the trades pay that year."""
    after_usd: Usd


class Metrics(trellis.Metrics):
    assets_usd: float
    """Every asset of the plan, growth assets and cash included."""
    liabilities_usd: float
    funded_status: float
    matching_usd: float
    """The bonds and cash the hedge is run with."""
    hedge_target: float
    hedge_ratio_before: float
    hedge_ratio: float
    """The assets' dollar duration, as a share of the liability's."""
    surplus_duration_gap: float
    """The assets' dollar duration less the liability's, in years of the liability."""
    funded_volatility_before: float
    funded_volatility: float
    """How much the funded status moves in a year from rates alone, in points of it."""
    curve_miss: float
    """The dollar duration misplaced along the curve against the target, as a share of the liability's."""
    matching_yield_before: float
    matching_yield: float
    credit_carry: float
    """What the matching portfolio earns over Treasuries, less expected loss."""
    credit_pct: float
    cash_cover: float
    turnover_pct: float
    cost_usd: float


RULES = RuleBook(
    Rule("hedge_ratio", "Hedge ratio from target", "Curve", "%", "at_most", "How far the hedge ratio is from what the glide path sets at the plan's funded status."),
    Rule("credit", "Credit", "Credit", "%", "at_most", "Corporate bonds, as a share of the matching portfolio."),
    ISSUER_CAP,
    Rule("strips", "STRIPS", "Liquidity", "%", "at_most", "STRIPS hedge the most per dollar, and pay nothing until they mature."),
    Rule(
        "cash_cover",
        "Benefits covered, five years",
        "Cash",
        "%",
        "at_least",
        "What the bonds pay over five years, as a share of the benefits due. Growth assets and contributions meet the rest.",
        hard=False,
    ),
    Rule("turnover", "Turnover", "Trading", "%", "at_most", "What is sold, as a share of the matching portfolio."),
    Rule("cash", "Cash left", "Cash", "%", "at_most", "The share of the matching portfolio left in cash."),
)
