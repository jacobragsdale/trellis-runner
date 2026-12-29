"""Typed model inputs and published results used by the Job. The HTTP contract lives in ui/openapi.json."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fi_core.views import ParamPreset, ValueFormat, ViewSpec
from fi_core.views.spec import GoodDirection, ReferenceComparison, RuleStatus, Side
from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

from trellis_worker.registry import ModelSummary

type RunStatus = Literal["Queued", "Running", "Cancelling", "Cancelled", "Completed", "Partial", "Rejected", "Failed"]
type OrderStatus = Literal["Active", "Cancelled"]
type PortfolioStatus = Literal["accepted", "rejected", "fault"]
type ChangeType = Literal["added", "removed", "modified", "unchanged"]
type PlainValue = str | int | float | bool | None

Identifier = Annotated[str, StringConstraints(min_length=1, max_length=64)]
MAX_ID = 2**53 - 1
"""Largest record ID that JavaScript can represent exactly."""
RecordId = Annotated[int, Field(gt=0, le=MAX_ID)]
MAX_TICKETS = 1_000


class Request(BaseModel):
    """Reject unknown fields on paper order requests."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, use_attribute_docstrings=True)


class Answer(BaseModel):
    """Shared serialization settings for worker results."""

    model_config = ConfigDict(use_attribute_docstrings=True, json_schema_serialization_defaults_required=True)


class KpiValue(Answer):
    """A headline number: a KPI of the model's spec, rolled up over the run's accepted portfolios."""

    key: str
    label: str
    format: ValueFormat
    good: GoodDirection
    help: str
    value: float | None
    """None when no portfolio was accepted, or the model reported none."""
    reference_label: str | None
    reference_comparison: ReferenceComparison | None
    """`at_most` and `at_least` are limits, `equal` a target, and `was` where the number stood before the run."""
    reference_value: float | None
    """What the value is held against, in the value's own unit."""
    reference_status: RuleStatus | None
    """`pass` or `fail` against a limit. Against an `equal` target, `pass` within 5% of it and `warn` beyond, or None where the
    KPI is neutral. Always None against what the number was: that is a baseline, which nothing passes or fails."""
    reference_delta: float | None
    """How far the value moved from what it was; None against a limit or a target."""


class RunSummary(Answer):
    """A run as a list shows it. Its proposals are never in here: read them a page at a time, or as Arrow."""

    id: int
    code: str
    """The run's name to a person: `TS-0001`."""
    model_id: str
    label: str
    preset_id: str | None
    """The preset the params are, exactly; None when they are none's."""
    status: RunStatus
    """`Completed`: every portfolio accepted. `Partial`: some. `Rejected`: none, each by the model's own rules. `Failed`: the
    run did not finish, or accepted none and a portfolio met a fault."""
    message: str
    """What stopped a run that failed."""
    params: dict[str, JsonValue]
    """Every param, defaults included."""
    as_of_date: date
    portfolio_count: int
    """`accepted_count`, `rejected_count` and `fault_count` add up to it once the run has solved."""
    accepted_count: int
    rejected_count: int
    """The portfolios the model's rules turned down: decisions, not errors."""
    fault_count: int
    """The portfolios on which the model's code raised. Any at all deserves a banner."""
    proposal_count: int
    active_order_count: int
    gross_notional_usd: float
    """The face of every proposed trade, bought and sold."""
    kpis: list[KpiValue]
    parent_run_id: int | None
    """The run this one replays."""
    sweep_id: int | None
    variant_index: int | None
    """The sweep's point this run was promoted from."""
    has_results: bool
    """It solved, so its tables, snapshot and proposals can be read."""
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    seconds: float | None
    """From start to finish, saving included."""


class Portfolio(Answer):
    """A portfolio the model can be run on, and what its listing says of it."""

    portfolio_id: str
    attributes: dict[str, PlainValue]


class ModelDetail(Answer):
    summary: ModelSummary
    view_spec: ViewSpec
    """The model's whole workspace: what the page draws, and how."""
    trellis_schema: dict[str, JsonValue]
    """`trellis.describe`: the params' JSON schema, and every dataset, result table and metric."""
    presets: list[ParamPreset]
    as_of_date: date
    """The date of the data a run reads, and so of the run."""
    portfolio_count: int
    sample_portfolios: list[Portfolio]


class RuleSummary(Answer):
    """One rule over every portfolio the run solved, accepted or not."""

    rule_id: str
    rule: str
    category: str
    unit: str
    detail: str
    worst_status: RuleStatus
    pass_count: int
    warn_count: int
    fail_count: int


class RejectionReason(Answer):
    """Portfolios turned down for the same cause. Where their numbers differ, `reason` has `…` in their place."""

    reason: str
    example: str
    """The whole reason one of them was given."""
    count: int
    portfolio_ids: list[str]
    """The first few."""
    is_fault: bool
    """The model's code raised, so this is an error to fix and not a decision."""


class PlanStep(Answer):
    """What one call of the model decides: one portfolio, or a group together."""

    group_id: str | None
    portfolio_ids: list[str]


class RunPlan(Answer):
    waves: list[list[PlanStep]]
    """The run in order. The steps of a wave do not see each other's results; the next wave sees them all."""
    tree: JsonValue
    """The plan as Trellis saved it: a portfolio's id, `{group, portfolios}`, or `{series: […]}` or `{parallel: […]}`."""


class DatasetInfo(Answer):
    name: str
    title: str
    row_count: int


class PortfolioResult(Answer):
    portfolio_id: str
    status: PortfolioStatus
    """`rejected` by the model's rules, or `fault`: its code raised."""
    is_fault: bool
    reasons: list[str]
    metrics: dict[str, float | None]
    """Every metric the model reported, for a rejected portfolio too where it got that far."""
    proposal_count: int
    gross_face_usd: float
    seconds: float


class Proposal(Answer):
    """A proposed trade of an accepted portfolio, and the order made of it."""

    portfolio_id: str
    proposal_id: str
    bond_id: str
    issuer_name: str | None
    side: Side
    face_usd: int
    """The most an order may ask for."""
    limit_price: float
    """The proposal's price, on the 1/10,000 point tick an order's must be on: send it back as it is to order at it."""
    net_money_usd: float
    """What the trade pays or raises, with accrued interest; always positive."""
    cost_usd: float
    extra: dict[str, PlainValue]
    """The spec's `blotter.extra_columns`."""
    compliance: dict[str, RuleStatus]
    """How the portfolio stands on each rule of the spec's `blotter.compliance_badges`."""
    active_order_id: int | None
    ordered_face_usd: int | None
    order_status: OrderStatus | None
    """The latest order's; None when it was never ordered. A cancelled one can be ordered again."""


class SharedResource(Answer):
    """One thing the run's portfolios draw on, such as a dealer's offer of a bond."""

    id: str
    label: str
    unit: str
    at_start: float
    """How much there was when the run began."""
    left: float
    """How much was left when this portfolio's step began."""


class StateBefore(Answer):
    run_id: int
    portfolio_id: str
    wave: int
    """The portfolio's wave, counting from 1."""
    group_id: str | None
    decided_before: list[str]
    """The portfolios whose results this state holds."""
    resources: list[SharedResource]
    state: JsonValue
    """The model's own state object, field by field."""


# sweeps


class SweepVariant(Answer):
    """One set of params the sweep solves."""

    variant_index: int
    label: str
    params: dict[str, JsonValue]
    param_value: JsonValue
    """The swept param's value; None in a sweep of presets."""
    preset_id: str | None


class SweepPoint(SweepVariant):
    """A variant solved. Its numbers are over the portfolios it accepted, so compare `accepted_count` too: a variant that
    turns the hard cases away looks better on average for it."""

    x_value: float | None
    y_value: float | None
    table_values: dict[str, float | None]
    """By metric: the spec's `sweep.table_metrics`."""
    accepted_count: int
    rejected_count: int
    fault_count: int
    seconds: float
    """The time its portfolios took to solve, added up."""
    is_frontier: bool
    """No other point is as good on both axes and better on one."""
    promoted_run_id: int | None
    """The latest full run made of this point."""


class ParamDiff(Answer):
    name: str
    label: str
    format: ValueFormat | None
    base: JsonValue
    compare: JsonValue


class KpiDiff(Answer):
    metric: str
    label: str
    format: ValueFormat
    good: GoodDirection
    base: float | None
    compare: float | None
    delta: float | None
    delta_pct: float | None
    """The change as a fraction of the base's size; None from zero."""


class PortfolioChange(Answer):
    portfolio_id: str
    base_status: PortfolioStatus | None
    """None where the run did not hold the portfolio."""
    compare_status: PortfolioStatus | None
    reason: str | None
    """Why the run that turned it down did."""


class PortfolioTransitions(Answer):
    """A fault counts as rejected here. The two runs' numbers compare like with like only when neither has portfolios of its
    own and none changed."""

    stayed_accepted: int
    newly_accepted: int
    newly_rejected: int
    stayed_rejected: int
    only_in_base: int
    only_in_compare: int
    changed_portfolios: list[PortfolioChange]


class BreakdownDiff(Answer):
    dimension: PlainValue
    base_value: float | None
    compare_value: float | None
    delta: float | None


class TradeDiffSummary(Answer):
    added_count: int
    removed_count: int
    modified_count: int
    unchanged_count: int
    base_gross_usd: float
    compare_gross_usd: float
    delta_gross_usd: float


class TradeDiff(Answer):
    change_type: ChangeType
    key: dict[str, PlainValue]
    """What makes it the same trade in both runs: the spec's `diff.trade_key`."""
    base: dict[str, PlainValue] | None
    """The trade in the base run, by the spec's `diff.trade_diff_columns` and the face, price and money every trade has;
    None for one the other run added."""
    compare: dict[str, PlainValue] | None
    changed_columns: list[str]
    delta_face_usd: float


class TradeDiffPage(Answer):
    total_count: int
    filtered_count: int
    limit: int
    offset: int
    items: list[TradeDiff]


class RunDiff(Answer):
    base_run: RunSummary
    compare_run: RunSummary
    param_diffs: list[ParamDiff]
    kpi_diffs: list[KpiDiff]
    portfolio_transitions: PortfolioTransitions
    breakdown_diffs: list[BreakdownDiff]
    trade_diff_summary: TradeDiffSummary
    trade_diffs: TradeDiffPage


# orders


class Ticket(Request):
    portfolio_id: Identifier
    proposal_id: Identifier
    face_usd: Annotated[int, Field(gt=0, le=10_000_000_000)]
    limit_price: Annotated[Decimal, Field(gt=0, le=1_000, decimal_places=4)]
    side: Side | None = None
    """The side the sender means to trade. Give it, and a ticket that is not the proposal's side is refused."""


IdempotencyKey = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class OrderRequest(Request):
    run_id: RecordId
    tickets: Annotated[list[Ticket], Field(min_length=1, max_length=MAX_TICKETS)]
    idempotency_key: IdempotencyKey | None = None
    """A name for this submission. Sent again with the same tickets, it answers with the batch it already made."""


class FilterOrderRequest(Request):
    """Order every matching proposal that has no active order, at its full face and its own price."""

    run_id: RecordId
    portfolio_id: Identifier | None = None
    side: Side | None = None
    search: Annotated[str, StringConstraints(max_length=100)] | None = None
    expected_count: Annotated[int, Field(gt=0)] | None = None
    """How many the sender saw. The batch is refused when that is not how many there are now."""
    idempotency_key: IdempotencyKey | None = None
