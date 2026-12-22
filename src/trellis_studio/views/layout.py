"""The Parallax layout, as `@basis/ui/analytics` reads it: a strict mirror of `packages/parallax/src/layout/*.ts`.

A layout dumped from here is what `<Chart layout>`, `<Pivot layout>` and `<Grid layout>` take, with nothing to translate.
Parallax refuses an unknown key, and a null where a field is only optional, so a layout writes the fields that differ
from their defaults and leaves out the rest. `tests/test_parallax_layouts.py` reads every model's layouts with Parallax's
own `checkLayout`, so the two cannot drift.

Pure: the standard library and pydantic, so a model's `describe_views` may import it."""

from collections.abc import Iterator, Mapping
from typing import Annotated, Literal, Self, cast, override

from pydantic import BaseModel, ConfigDict, Field, GetJsonSchemaHandler, SerializerFunctionWrapHandler, model_serializer, model_validator
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import CoreSchema

type Scalar = str | float | int | bool | None
type FilterOp = Literal["eq", "ne", "lt", "le", "gt", "ge", "in", "not_in", "is_null", "is_not_null", "contains", "not_contains", "starts_with", "ends_with"]
type Comparison = Literal["gt", "ge", "lt", "le", "eq", "ne"]
type Tone = Literal["positive", "negative", "warning", "info", "neutral"]
type ChartKind = Literal["line", "area", "bar", "scatter", "heatmap", "histogram", "pie", "waterfall"]
type Aggregation = Literal["count", "count_all", "sum", "mean", "weighted_mean", "min", "max", "first", "last", "distinct_count", "variance", "std_dev", "median", "percentile"]
type ShowAs = Literal["value", "percent_of_grand_total", "percent_of_column_total", "percent_of_row_total", "percent_of_parent", "running_total"]
type NamedOrder = Literal["text", "tenor", "rating"]

GROUPED_KINDS: frozenset[str] = frozenset({"bar", "heatmap", "pie", "waterfall"})
"""Charts that draw the layout's `group_by`, `split_by` and `measures`. The others draw rows, by the chart's `x` and `y`."""


class LayoutPart(BaseModel):
    """Base of every piece of a layout: immutable, no unknown key, and dumped without the fields left at their defaults."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False, use_attribute_docstrings=True)

    @model_serializer(mode="wrap")
    def _without_defaults(self, handler: SerializerFunctionWrapHandler) -> dict[str, object]:
        """Every field is written by its alias, `from`, however it is dumped: Parallax knows no other name for it."""
        written = cast("dict[str, object]", handler(self))
        kept: dict[str, object] = {}
        for name, field in type(self).model_fields.items():
            if field.is_required() or getattr(self, name) != field.get_default(call_default_factory=True):
                alias = field.serialization_alias or name
                kept[alias] = written[alias] if alias in written else written[name]
        return kept

    @classmethod
    @override
    def __get_pydantic_json_schema__(cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler) -> JsonSchemaValue:
        """The schema of what is written: the same fields, those with a default optional. Without this, the serializer above
        would make it an object of anything."""
        return handler(cast("CoreSchema", _as_fields(cast("Mapping[str, object]", core_schema))))


def _as_fields(core_schema: Mapping[str, object]) -> dict[str, object]:
    """A model's core schema without its own serializer, found inside whatever validators wrap the model."""
    inner = core_schema.get("schema")
    found = {key: value for key, value in core_schema.items() if key != "serialization"}
    return found if core_schema["type"] == "model" or not isinstance(inner, dict) else found | {"schema": _as_fields(cast("dict[str, object]", inner))}


class LayoutFormat(LayoutPart):
    """How a number, or an instant, reads."""

    decimals: Annotated[int, Field(ge=0, le=30)] | None = None
    thousands: bool | None = None
    percent: bool = False
    """Multiplies a fraction by 100: 0.0525 reads `5.25%`."""
    abbreviate: Literal["thousands", "millions", "billions"] | None = None
    suffixes: Literal["amount", "par"] | None = None
    """`par` writes `M`, `MM` and `BN`, as bond markets do."""
    bps: bool | None = None
    """Writes a fraction in basis points: 0.0025 reads `25 bp`."""
    thirty_seconds: Literal["thirty_seconds", "halves", "quarters", "eighths"] | None = None
    negative: Literal["minus", "parentheses"] = "minus"
    zone: str | None = None
    precision: Literal["seconds", "milliseconds", "microseconds"] = "seconds"


class Measure(LayoutPart):
    """An aggregate of a column, or `count_all`, which counts rows and names none."""

    aggregate: Aggregation
    column: str | None = None
    percentile: Annotated[float, Field(ge=0, le=1)] | None = None
    weight: str | None = None
    unit_column: str | None = None
    show_as: ShowAs = "value"
    format: LayoutFormat | None = None
    title: str | None = None
    width: Annotated[int, Field(ge=0)] | None = None

    @model_validator(mode="after")
    def _names_what_it_reads(self) -> Self:
        if self.aggregate != "count_all" and self.column is None:
            msg = f"a {self.aggregate} measure names the column it reads"
            raise ValueError(msg)
        if (self.aggregate == "weighted_mean") != (self.weight is not None):
            msg = "weight goes with weighted_mean, and weighted_mean needs one"
            raise ValueError(msg)
        if (self.aggregate == "percentile") != (self.percentile is not None):
            msg = "percentile goes with the percentile aggregate, which needs one"
            raise ValueError(msg)
        return self

    def columns(self) -> Iterator[str]:
        yield from (name for name in (self.column, self.weight, self.unit_column) if name is not None)


class Filter(LayoutPart):
    column: str
    op: FilterOp
    value: Scalar = None
    values: tuple[Scalar, ...] = ()
    columns: tuple[str, ...] = ()


class Sort(LayoutPart):
    column: str
    descending: bool = False


class ByMeasure(LayoutPart):
    measure: Annotated[int, Field(ge=0)]


class GroupSort(LayoutPart):
    by: Literal["key"] | ByMeasure = "key"
    descending: bool = False


class Having(LayoutPart):
    measure: Annotated[int, Field(ge=0)]
    op: Comparison
    value: float


class TopN(LayoutPart):
    n: Annotated[int, Field(ge=0)]
    measure: Annotated[int, Field(ge=0)]
    largest: bool = True
    other: bool = True


class ListedOrder(LayoutPart):
    values: tuple[str, ...]


class OrderBy(LayoutPart):
    by: str


class AxisRange(LayoutPart):
    from_: float = Field(alias="from", serialization_alias="from")
    to: float


class ChartSettings(LayoutPart):
    """What a layout draws as a chart."""

    kind: ChartKind
    x: str = ""
    y: tuple[str, ...] = ()
    y_right: tuple[str, ...] = ()
    series: str | None = None
    axis: Literal["value", "tenor"] = "value"
    log_y: bool = False
    stacked: bool = False
    horizontal: bool = False
    hidden: tuple[str, ...] = ()
    compare: bool = False
    events: str | None = None
    donut: bool = True
    labels: bool = True
    size: str | None = None
    id: str | None = None
    tooltip: tuple[str, ...] | None = None
    fit: str | None = None
    tenor_spacing: Literal["even", "length"] | None = None
    reverse_y: bool | None = None
    reverse_y_right: bool | None = None
    rising: Literal["gain", "loss"] | None = None

    @model_validator(mode="after")
    def _draws_what_it_is_given(self) -> Self:
        """The settings Parallax would refuse in place of the plot, refused here instead."""
        if self.stacked and self.kind != "bar":
            msg = f"only a bar chart stacks, not a {self.kind} chart"
            raise ValueError(msg)
        if self.log_y and self.kind in GROUPED_KINDS:
            msg = f"a {self.kind} chart has no log scale"
            raise ValueError(msg)
        if self.y_right and self.kind not in {"line", "area"}:
            msg = f"only a line or area chart has a right axis, not a {self.kind} chart"
            raise ValueError(msg)
        if self.kind in {"line", "area", "scatter"} and not (self.x and self.y):
            msg = f"a {self.kind} chart names its x and y columns"
            raise ValueError(msg)
        if self.kind == "histogram" and not self.x:
            msg = "a histogram names the column it bins, as x"
            raise ValueError(msg)
        if self.kind in GROUPED_KINDS and (self.x or self.y or self.series is not None):
            msg = f"a {self.kind} chart draws the layout's group_by, split_by and measures: leave out x, y and series"
            raise ValueError(msg)
        return self

    def columns(self) -> Iterator[str]:
        if self.x:
            yield self.x
        yield from (*self.y, *self.y_right, *(self.tooltip or ()))
        yield from (name for name in (self.series, self.events, self.size, self.id, self.fit) if name is not None)


class BarCell(LayoutPart):
    kind: Literal["bar"]
    from_: Literal["zero", "min"] = Field("zero", alias="from", serialization_alias="from")


class HeatCell(LayoutPart):
    kind: Literal["heat"]
    scale: Literal["sequential", "diverging"] = "sequential"


class BadgeCell(LayoutPart):
    kind: Literal["badge"]
    values: dict[str, Tone] = {}


class SparklineCell(LayoutPart):
    kind: Literal["sparkline"]


class LinkCell(LayoutPart):
    kind: Literal["link"]


type Cell = Annotated[BarCell | HeatCell | BadgeCell | SparklineCell | LinkCell, Field(discriminator="kind")]


class Condition(LayoutPart):
    op: FilterOp
    value: Scalar = None
    values: tuple[Scalar, ...] = ()


class CellStyle(LayoutPart):
    tone: Tone | None = None
    fill: bool = False
    bold: bool = False


class CellRule(LayoutPart):
    when: Condition
    format: CellStyle


class Layout(LayoutPart):
    """A view of one dataset: a grid, a pivot, or a chart when `chart` is set."""

    columns: tuple[str, ...] = ()
    group_by: tuple[str, ...] = ()
    split_by: tuple[str, ...] = ()
    measures: tuple[Measure, ...] = ()
    filters: tuple[Filter, ...] = ()
    sort: tuple[Sort, ...] = ()
    group_sort: GroupSort = GroupSort()
    having: tuple[Having, ...] = ()
    top_n: TopN | None = None
    expand_depth: Annotated[int, Field(ge=0)] = 0
    formats: dict[str, LayoutFormat] = {}
    column_widths: dict[str, int] = {}
    chart: ChartSettings | None = None
    pinned: tuple[str, ...] = ()
    titles: dict[str, str] = {}
    totals: tuple[Measure, ...] = ()
    detail: bool = False
    orders: dict[str, NamedOrder | ListedOrder | OrderBy] | None = None
    cells: dict[str, Cell] | None = None
    rules: dict[str, tuple[CellRule, ...]] | None = None

    @model_validator(mode="after")
    def _holds_together(self) -> Self:
        for index in self._measure_references():
            if index >= len(self.measures):
                msg = f"a sort, having or top_n names measure {index}, and the layout has {len(self.measures)}"
                raise ValueError(msg)
        if self.chart is not None and self.chart.kind in GROUPED_KINDS and not (self.group_by and self.measures):
            msg = f"a {self.chart.kind} chart needs the layout's group_by and measures"
            raise ValueError(msg)
        if self.chart is not None and self.chart.kind == "heatmap" and not self.split_by:
            msg = "a heatmap needs split_by, whose values are its rows"
            raise ValueError(msg)
        if self.chart is not None and self.chart.kind in {"pie", "waterfall"} and (len(self.measures) != 1 or self.split_by):
            msg = f"a {self.chart.kind} chart draws one measure of its groups, with no split_by"
            raise ValueError(msg)
        return self

    def _measure_references(self) -> Iterator[int]:
        if isinstance(self.group_sort.by, ByMeasure):
            yield self.group_sort.by.measure
        yield from (item.measure for item in self.having)
        if self.top_n is not None:
            yield self.top_n.measure

    def references(self) -> Iterator[tuple[str, str]]:
        """Every column the layout names, with where it names it, for a check against the dataset's own."""
        for place in ("columns", "group_by", "split_by", "pinned"):
            yield from ((place, name) for name in cast("tuple[str, ...]", getattr(self, place)))
        for place in ("formats", "titles", "orders", "cells", "rules"):
            yield from ((place, name) for name in cast("Mapping[str, object] | None", getattr(self, place)) or {})
        yield from (("column_widths", name) for name in self.column_widths if name != "__tree")
        yield from (("orders", order.by) for order in (self.orders or {}).values() if isinstance(order, OrderBy))
        yield from (("sort", item.column) for item in self.sort)
        yield from (("filters", name) for item in self.filters for name in (item.column, *item.columns))
        yield from (("measures", name) for item in (*self.measures, *self.totals) for name in item.columns())
        if self.chart is not None:
            yield from (("chart", name) for name in self.chart.columns())
