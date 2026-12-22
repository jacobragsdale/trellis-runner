"""`ViewSpec`: what a model says about its own workspace, as data. The frontend renders any model from this, with no page
of its own per model: the catalogue card, the parameter form, the KPI strip, the tabs of charts, pivots and grids, the
sweep's frontier, the run diff and the order blotter.

Numbers follow one rule everywhere: a `percent` or `bps` value is a fraction. 0.0525 is 5.25%, and 0.0045 is 45 bp.

Pure: the standard library and pydantic. `trellis_studio.views.validate` checks a spec against its model."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from trellis_studio.views.layout import Layout, LayoutFormat, Tone

SPEC_VERSION = 1

type Mandate = Literal["muni_sma", "taxable_sma", "institutional", "insurance"]
type Direction = Literal["buy_only", "sell_only", "mixed"]
type Side = Literal["Buy", "Sell"]
type FormatKind = Literal["currency", "percent", "bps", "years", "ratio", "number", "integer"]
type GoodDirection = Literal["up", "down", "target_zero", "neutral"]
type ColumnType = Literal["string", "int", "float", "bool", "date", "datetime"]
type ColumnRole = Literal["identifier", "dimension", "measure"]
type Rollup = Literal["sum", "mean", "weighted_mean", "min", "max"]
type Control = Literal["slider", "number", "toggle", "select"]
type RuleStatus = Literal["pass", "warn", "fail"]
type ReferenceComparison = Literal["at_most", "at_least", "equal", "was"]
type ParamValue = float | int | str | bool

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)]
Text = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]


class SpecPart(BaseModel):
    """Base of every part of a spec: immutable, and strict about its keys."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False, use_attribute_docstrings=True)


# numbers


class ValueFormat(SpecPart):
    """How one number outside a Parallax view reads: a KPI, a parameter, an axis of the sweep."""

    kind: FormatKind
    decimals: Annotated[int, Field(ge=0, le=6)] = 2
    abbreviate: Literal["thousands", "millions", "billions"] | None = None
    signed: bool = False
    """Writes a plus sign on a gain, as a change does."""
    change_in: Literal["points", "bps"] = "points"
    """How far apart two percentages are reads in: a yield moves by basis points, and a share of something by points."""

    @model_validator(mode="after")
    def _only_a_percentage_changes_in_bps(self) -> Self:
        if self.change_in == "bps" and self.kind != "percent":
            msg = f"a {self.kind} changes in its own unit: change_in is for a percent"
            raise ValueError(msg)
        return self


class Reference(SpecPart):
    """What a KPI is read against: a fixed value, one of the run's params, or another of the model's metrics."""

    source: Literal["value", "param", "metric"]
    label: Text
    value: float | None = None
    key: str | None = None
    comparison: ReferenceComparison
    """`at_most` and `at_least` are limits, and `equal` a target. `was` is where the number stood before the run, which it
    may move from either way: a baseline, with no verdict."""

    @model_validator(mode="after")
    def _says_which(self) -> Self:
        if (self.source == "value") != (self.value is not None) or (self.source == "value") == (self.key is not None):
            msg = "a value reference gives value, and a param or metric reference gives key"
            raise ValueError(msg)
        if self.comparison == "was" and self.source != "metric":
            msg = f"{self.label}: what a number was is measured, so a `was` reference names a metric"
            raise ValueError(msg)
        return self


# identity


class ParamPreset(SpecPart):
    """A named set of params. `params` holds only what differs from the model's defaults; `params/<id>.json` in the
    model's folder holds the whole set."""

    id: Slug
    label: Text
    description: Text
    params: dict[str, ParamValue]
    expects_rejections: bool = False
    """The preset is tight enough to reject some of the fixture's portfolios, by design."""


# parameters


class ParamFieldSpec(SpecPart):
    """One parameter's control."""

    name: str
    """The `Params` field, by its dotted path where it is nested."""
    label: Text
    control: Control
    help: Text
    default: ParamValue
    unit: str | None = None
    min: float | None = None
    max: float | None = None
    step: Annotated[float, Field(gt=0)] | None = None
    format: ValueFormat | None = None
    options: tuple[ParamOption, ...] = ()
    sweepable: bool = False
    default_sweep_values: tuple[ParamValue, ...] = ()


class ParamOption(SpecPart):
    value: str
    label: Text


class ParamGroupSpec(SpecPart):
    id: Slug
    title: Text
    description: str = ""
    fields: tuple[ParamFieldSpec, ...] = Field(min_length=1)
    collapsed: bool = False
    """Starts closed, for settings few users change."""


# headline numbers


class KpiSpec(SpecPart):
    """A headline card. A run of many portfolios shows one number: `rollup` says how their metrics combine."""

    key: str
    """A field of the model's `Metrics`, or of its `GroupMetrics` when `source` says so."""
    label: Text
    format: ValueFormat
    good: GoodDirection = "neutral"
    source: Literal["metrics", "group_metrics"] = "metrics"
    rollup: Rollup = "sum"
    weight: str | None = None
    """The metric that weights a `weighted_mean`."""
    reference: Reference | None = None
    help: str = ""

    @model_validator(mode="after")
    def _weights_a_weighted_mean(self) -> Self:
        if (self.rollup == "weighted_mean") != (self.weight is not None):
            msg = f"KPI {self.key}: weight goes with weighted_mean, which needs one"
            raise ValueError(msg)
        return self


# datasets


class ColumnSpec(SpecPart):
    name: str
    label: Text
    dtype: ColumnType
    role: ColumnRole
    nullable: bool = False
    format: LayoutFormat | None = None
    description: str = ""


class DatasetSpec(SpecPart):
    """One Arrow table the model's `build_analysis_datasets` yields from a saved run."""

    name: Slug
    title: Text
    grain: Text
    """What one row is, such as `one row per proposed trade`."""
    key: tuple[str, ...]
    columns: tuple[ColumnSpec, ...] = Field(min_length=1)

    def column(self, name: str) -> ColumnSpec | None:
        return next((column for column in self.columns if column.name == name), None)


# panels


class LayoutVariant(SpecPart):
    """Another way to look at the same card."""

    id: Slug
    label: Text
    layout: Layout


class _Panel(SpecPart):
    id: Slug
    title: Text
    subtitle: str = ""
    """What to look for, in a sentence."""
    dataset: str
    span: Annotated[int, Field(ge=3, le=12)] = 6
    """Columns of a twelve-column page."""
    height: Literal["sm", "md", "lg", "xl"] = "md"
    empty_message: str | None = None
    """What it says over a table with no rows; without one, the app says whether anything was accepted."""


class _LaidOut(_Panel):
    layout: Layout
    layout_label: Text = "Default"
    """What the first variant is called beside the others."""
    variants: tuple[LayoutVariant, ...] = ()
    cross_filter_column: str | None = None
    """Choosing a mark or a row here filters every panel of the tab whose dataset has this column to its value."""

    def layouts(self) -> tuple[tuple[str, Layout], ...]:
        return (("layout", self.layout), *((f"variants.{variant.id}", variant.layout) for variant in self.variants))


class ChartPanelSpec(_LaidOut):
    """Parallax's `<Chart>`."""

    type: Literal["chart"] = "chart"

    @model_validator(mode="after")
    def _is_drawn(self) -> Self:
        if missing := [where for where, layout in self.layouts() if layout.chart is None]:
            msg = f"chart panel {self.id}: {missing} set no chart"
            raise ValueError(msg)
        return self


class PivotPanelSpec(_LaidOut):
    """Parallax's `<Pivot>`."""

    type: Literal["pivot"] = "pivot"

    @model_validator(mode="after")
    def _is_grouped(self) -> Self:
        if missing := [where for where, layout in self.layouts() if layout.chart is not None or not (layout.group_by and layout.measures)]:
            msg = f"pivot panel {self.id}: {missing} must group rows and measure them, and draw no chart"
            raise ValueError(msg)
        return self


class GridPanelSpec(_LaidOut):
    """Parallax's `<Grid>`."""

    type: Literal["grid"] = "grid"
    row_key: str | None = None
    """The column that identifies a row, where the page lets a user choose rows."""

    @model_validator(mode="after")
    def _is_flat(self) -> Self:
        if wrong := [where for where, layout in self.layouts() if layout.chart is not None or (layout.group_by and not layout.detail)]:
            msg = f"grid panel {self.id}: {wrong} must list rows, with no chart, and groups only as detail"
            raise ValueError(msg)
        return self


class CompliancePanelSpec(_Panel):
    """The rule checks of a dataset with the standard compliance columns, as a table or cards. With many portfolios the
    page rolls a rule up to its worst status and counts each."""

    type: Literal["compliance"] = "compliance"
    display: Literal["table", "cards"] = "table"
    rule_column: str = "rule"
    category_column: str = "category"
    status_column: str = "status"
    actual_column: str = "actual"
    limit_column: str = "limit"
    unit_column: str = "unit"
    detail_column: str = "detail"

    def columns(self) -> tuple[str, ...]:
        return (self.rule_column, self.category_column, self.status_column, self.actual_column, self.limit_column, self.unit_column, self.detail_column)


class PlanPanelSpec(_Panel):
    """The run's `trellis.Plan` as waves and groups, from the snapshot's `plan`, beside what each step took from the
    shared state: `dataset` has a row per portfolio and resource, with what was there before and after."""

    type: Literal["plan"] = "plan"
    portfolio_column: str = "portfolio_id"
    wave_column: str
    resource_column: str
    before_column: str
    taken_column: str
    after_column: str

    def columns(self) -> tuple[str, ...]:
        return (self.portfolio_column, self.wave_column, self.resource_column, self.before_column, self.taken_column, self.after_column)


type PanelSpec = Annotated[ChartPanelSpec | PivotPanelSpec | GridPanelSpec | CompliancePanelSpec | PlanPanelSpec, Field(discriminator="type")]


class ViewTabSpec(SpecPart):
    id: Slug
    title: Text
    description: str = ""
    panels: tuple[PanelSpec, ...] = Field(min_length=1)


# sweeps, diffs and orders


class MetricAxis(SpecPart):
    """One axis of a sweep's trade-off chart, or one column of its table."""

    metric: str
    label: Text
    format: ValueFormat
    rollup: Rollup = "sum"
    weight: str | None = None
    good: GoodDirection = "neutral"

    @model_validator(mode="after")
    def _weights_a_weighted_mean(self) -> Self:
        if (self.rollup == "weighted_mean") != (self.weight is not None):
            msg = f"axis {self.metric}: weight goes with weighted_mean, which needs one"
            raise ValueError(msg)
        return self


class SweepSpec(SpecPart):
    """What a sweep varies and what it trades off."""

    default_param: str
    x: MetricAxis
    y: MetricAxis
    frontier: Literal["min_x_max_y", "min_x_min_y", "max_x_max_y", "max_x_min_y"]
    """Which corner is best, so the page can draw the efficient points."""
    reading: Text
    """What moving along the frontier buys, and what it costs."""
    table_metrics: tuple[MetricAxis, ...] = Field(min_length=1)


class DiffSpec(SpecPart):
    """How two runs of the model compare."""

    headline_metrics: tuple[MetricAxis, ...] = Field(min_length=1)
    breakdown_title: Text
    breakdown_dataset: str
    dimension_column: str
    metric_column: str
    metric_label: Text
    metric_rollup: Literal["sum", "mean", "max"] = "sum"
    before_after_layout: Layout
    """The chart each run is drawn with, side by side or overlaid, over `breakdown_dataset`."""
    trade_dataset: str = "proposals"
    trade_key: tuple[str, ...] = ("portfolio_id", "bond_id", "side")
    """What makes a trade in one run the same trade in the other."""
    trade_diff_columns: tuple[str, ...] = Field(min_length=1)


class BlotterColumn(SpecPart):
    column: str
    label: Text
    good: GoodDirection = "neutral"


class ComplianceBadge(SpecPart):
    rule_id: str
    label: Text
    tone_when_pass: Tone = "positive"  # noqa: S105 -- a colour, not a password


class BlotterSpec(SpecPart):
    """How the model's proposals become orders."""

    dataset: str = "proposals"
    allowed_sides: tuple[Side, ...] = Field(min_length=1)
    lot_increment_usd: Annotated[int, Field(gt=0)]
    min_trade_usd: Annotated[int, Field(gt=0)]
    price_tolerance_pts: Annotated[float, Field(gt=0)]
    """How far from the proposal's price a limit may be moved, in points of price."""
    extra_columns: tuple[BlotterColumn, ...] = Field(min_length=1)
    compliance_badges: tuple[ComplianceBadge, ...] = Field(min_length=1)
    submit_label: Text
    guardrail_notes: tuple[Text, ...] = Field(min_length=1)


class ViewSpec(SpecPart):
    """A model's whole workspace."""

    spec_version: Literal[1] = SPEC_VERSION
    model_id: Slug
    title: Text
    short_title: Text
    mandate: Mandate
    direction: Direction
    summary: Text
    methodology: Text
    """How the model decides, in a few sentences a portfolio manager would accept."""
    tags: tuple[Text, ...] = Field(min_length=1)
    uses_plan: bool = False
    uses_state: bool = False
    recommended_workers: Annotated[int, Field(ge=1, le=16)] = 1
    """Worker processes worth starting for its usual run: more than one only for a book of many portfolios."""
    portfolio_noun: Text = "portfolio"
    """What the desk calls one of its portfolios, such as `client account` or `plan`."""
    presets: tuple[ParamPreset, ...] = Field(min_length=1)
    params_ui: tuple[ParamGroupSpec, ...] = Field(min_length=1)
    kpis: tuple[KpiSpec, ...] = Field(min_length=3)
    datasets: tuple[DatasetSpec, ...] = Field(min_length=1)
    views: tuple[ViewTabSpec, ...] = Field(min_length=2, max_length=4)
    sweep: SweepSpec
    diff: DiffSpec
    blotter: BlotterSpec

    def dataset(self, name: str) -> DatasetSpec | None:
        return next((dataset for dataset in self.datasets if dataset.name == name), None)

    def param_fields(self) -> dict[str, ParamFieldSpec]:
        return {field.name: field for group in self.params_ui for field in group.fields}
