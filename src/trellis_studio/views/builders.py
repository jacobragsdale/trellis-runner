"""Short ways to write a `ViewSpec`: formats, layouts per chart kind, parameter fields read from a model's `Params`, and
datasets read from the `Row` classes a model already declares, so a column's name, type, format and meaning are written
once.

Pure: the standard library and pydantic. A row or params class is read through pydantic alone, and a display marker
through the `to_wire` it carries, so nothing here imports trellis or fi-core."""

import types
import typing
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from typing import Annotated, Literal, TypeAliasType, Union, cast, get_args, get_origin

from pydantic import BaseModel
from pydantic.fields import FieldInfo

from trellis_studio.views.layout import (
    BadgeCell,
    BarCell,
    ByMeasure,
    Cell,
    CellRule,
    CellStyle,
    ChartSettings,
    Condition,
    GroupSort,
    HeatCell,
    Layout,
    LayoutFormat,
    LinkCell,
    ListedOrder,
    Measure,
    NamedOrder,
    OrderBy,
    ShowAs,
    Sort,
    Tone,
    TopN,
)
from trellis_studio.views.spec import (
    ChartPanelSpec,
    ColumnRole,
    ColumnSpec,
    ColumnType,
    CompliancePanelSpec,
    Control,
    DatasetSpec,
    GoodDirection,
    GridPanelSpec,
    KpiSpec,
    LayoutVariant,
    MetricAxis,
    PanelSpec,
    ParamFieldSpec,
    ParamOption,
    ParamValue,
    PivotPanelSpec,
    PlanPanelSpec,
    Reference,
    Rollup,
    ValueFormat,
    ViewTabSpec,
)

# value formats, for numbers outside a Parallax view


def currency(decimals: int = 0, *, abbreviate: Literal["thousands", "millions", "billions"] | None = None, signed: bool = False) -> ValueFormat:
    return ValueFormat(kind="currency", decimals=decimals, abbreviate=abbreviate, signed=signed)


def percent(decimals: int = 2, *, signed: bool = False) -> ValueFormat:
    return ValueFormat(kind="percent", decimals=decimals, signed=signed)


def bps(decimals: int = 0, *, signed: bool = False) -> ValueFormat:
    return ValueFormat(kind="bps", decimals=decimals, signed=signed)


def years(decimals: int = 2, *, signed: bool = False) -> ValueFormat:
    return ValueFormat(kind="years", decimals=decimals, signed=signed)


def ratio(decimals: int = 2, *, signed: bool = False) -> ValueFormat:
    return ValueFormat(kind="ratio", decimals=decimals, signed=signed)


def number(decimals: int = 1, *, signed: bool = False) -> ValueFormat:
    return ValueFormat(kind="number", decimals=decimals, signed=signed)


INTEGER = ValueFormat(kind="integer", decimals=0)
USD = currency()
USD_THOUSANDS = currency(1, abbreviate="thousands")
USD_MILLIONS = currency(2, abbreviate="millions")

# layout formats, for a Parallax view

PCT = LayoutFormat(percent=True, decimals=2)
PCT1 = LayoutFormat(percent=True, decimals=1)
BP = LayoutFormat(bps=True, decimals=0)
BP1 = LayoutFormat(bps=True, decimals=1)
DOLLARS = LayoutFormat(decimals=0)
DOLLARS_K = LayoutFormat(abbreviate="thousands", decimals=0)
DOLLARS_M = LayoutFormat(abbreviate="millions", decimals=1)
YEAR = LayoutFormat(thousands=False, decimals=0)
WHOLE = LayoutFormat(decimals=0)
TWO_DP = LayoutFormat(decimals=2)
THREE_DP = LayoutFormat(decimals=3)

GOOD_BAD: dict[str, Tone] = {"pass": "positive", "warn": "warning", "fail": "negative"}
SIDES: dict[str, Tone] = {"Buy": "positive", "Sell": "negative"}

# measures


def total(column: str, title: str | None = None, *, fmt: LayoutFormat | None = None, show_as: ShowAs = "value") -> Measure:
    return Measure(aggregate="sum", column=column, title=title, format=fmt, show_as=show_as)


def average(column: str, weight: str | None = None, title: str | None = None, *, fmt: LayoutFormat | None = None) -> Measure:
    """The mean of a column, weighted when `weight` names a column."""
    return Measure(aggregate="mean" if weight is None else "weighted_mean", column=column, weight=weight, title=title, format=fmt)


def largest(column: str, title: str | None = None, *, fmt: LayoutFormat | None = None) -> Measure:
    return Measure(aggregate="max", column=column, title=title, format=fmt)


def smallest(column: str, title: str | None = None, *, fmt: LayoutFormat | None = None) -> Measure:
    return Measure(aggregate="min", column=column, title=title, format=fmt)


def rows(title: str = "Rows") -> Measure:
    return Measure(aggregate="count_all", title=title, format=WHOLE)


def distinct(column: str, title: str) -> Measure:
    return Measure(aggregate="distinct_count", column=column, title=title, format=WHOLE)


# layouts

type Orders = Mapping[str, NamedOrder | Sequence[str] | OrderBy]


def _orders(orders: Orders | None) -> dict[str, NamedOrder | ListedOrder | OrderBy] | None:
    if orders is None or len(orders) == 0:
        return None
    found: dict[str, NamedOrder | ListedOrder | OrderBy] = {}
    for name, order in orders.items():
        # a `str` here is one of the named orders: `Orders` allows no other
        found[name] = cast("NamedOrder", order) if isinstance(order, str) else order if isinstance(order, OrderBy) else ListedOrder(values=tuple(order))
    return found


def by_measure(index: int = 0, *, descending: bool = True) -> GroupSort:
    """Groups ordered by a measure rather than by their name."""
    return GroupSort(by=ByMeasure(measure=index), descending=descending)


def top(count: int, measure: int = 0) -> TopN:
    """The `count` largest groups by a measure, without a group for the rest."""
    return TopN(n=count, measure=measure, other=False)


def bars(
    group_by: str | Sequence[str],
    measures: Measure | Sequence[Measure],
    *,
    split_by: str | None = None,
    stacked: bool = False,
    horizontal: bool = False,
    orders: Orders | None = None,
    sort: GroupSort | None = None,
    top_n: TopN | None = None,
    rising: Literal["gain", "loss"] | None = None,
) -> Layout:
    return Layout(
        group_by=_many(group_by),
        split_by=() if split_by is None else (split_by,),
        measures=_measures(measures),
        orders=_orders(orders),
        group_sort=sort or GroupSort(),
        top_n=top_n,
        chart=ChartSettings(kind="bar", stacked=stacked, horizontal=horizontal, rising=rising),
    )


def heatmap(column: str, row: str, measure: Measure, *, orders: Orders | None = None) -> Layout:
    return Layout(group_by=(column,), split_by=(row,), measures=(measure,), orders=_orders(orders), chart=ChartSettings(kind="heatmap"))


def donut(group_by: str, measure: Measure, *, orders: Orders | None = None, sort: GroupSort | None = None, top_n: TopN | None = None) -> Layout:
    return Layout(group_by=(group_by,), measures=(measure,), orders=_orders(orders), group_sort=sort or GroupSort(), top_n=top_n, chart=ChartSettings(kind="pie"))


def waterfall(group_by: str, measure: Measure, *, orders: Orders, rising: Literal["gain", "loss"] | None = None) -> Layout:
    """Steps in the order given, ending on their total."""
    return Layout(group_by=(group_by,), measures=(measure,), orders=_orders(orders), chart=ChartSettings(kind="waterfall", rising=rising))


def lines(
    x: str,
    y: str | Sequence[str],
    *,
    series: str | None = None,
    tenor: bool = False,
    area: bool = False,
    right: Sequence[str] = (),
    reverse_y: bool = False,
    orders: Orders | None = None,
    sort: Sequence[Sort] = (),
) -> Layout:
    return Layout(
        orders=_orders(orders),
        sort=tuple(sort),
        chart=ChartSettings(
            kind="area" if area else "line", x=x, y=_many(y), y_right=tuple(right), series=series, axis="tenor" if tenor else "value", reverse_y=True if reverse_y else None
        ),
    )


def dots(x: str, y: str, *, id: str, series: str | None = None, size: str | None = None, tooltip: Sequence[str] = (), fit: str | None = None) -> Layout:  # noqa: A002 -- the layout's name for it
    return Layout(chart=ChartSettings(kind="scatter", x=x, y=(y,), series=series, size=size, id=id, tooltip=tuple(tooltip) or None, fit=fit))


def histogram(x: str, *, series: str | None = None) -> Layout:
    return Layout(chart=ChartSettings(kind="histogram", x=x, series=series))


def pivot(
    group_by: Sequence[str], measures: Sequence[Measure], *, split_by: Sequence[str] = (), orders: Orders | None = None, expand_depth: int = 0, sort: GroupSort | None = None
) -> Layout:
    return Layout(group_by=tuple(group_by), split_by=tuple(split_by), measures=tuple(measures), orders=_orders(orders), expand_depth=expand_depth, group_sort=sort or GroupSort())


def table(
    columns: Sequence[str],
    *,
    pinned: Sequence[str] = (),
    sort: Sequence[str] = (),
    cells: Mapping[str, Cell] | None = None,
    rules: Mapping[str, Sequence[CellRule]] | None = None,
    totals: Sequence[str] = (),
    orders: Orders | None = None,
    group_by: Sequence[str] = (),
) -> Layout:
    """A grid of `columns`. A `sort` column led by `-` sorts largest first."""
    return Layout(
        columns=tuple(columns),
        pinned=tuple(pinned),
        sort=tuple(Sort(column=name.removeprefix("-"), descending=name.startswith("-")) for name in sort),
        cells=None if cells is None else dict(cells),
        rules={name: tuple(found) for name, found in rules.items()} if rules is not None else None,
        totals=tuple(Measure(aggregate="sum", column=name) for name in totals),
        orders=_orders(orders),
        group_by=tuple(group_by),
        detail=bool(group_by),
    )


def _many(value: str | Sequence[str]) -> tuple[str, ...]:
    return (value,) if isinstance(value, str) else tuple(value)


def _measures(value: Measure | Sequence[Measure]) -> tuple[Measure, ...]:
    return (value,) if isinstance(value, Measure) else tuple(value)


# cells

BAR = BarCell(kind="bar")
HEAT = HeatCell(kind="heat")
DIVERGING = HeatCell(kind="heat", scale="diverging")
LINK = LinkCell(kind="link")
SIDE = BadgeCell(kind="badge", values=SIDES)
STATUS = BadgeCell(kind="badge", values=GOOD_BAD)


def badge(**tones: Tone) -> BadgeCell:
    return BadgeCell(kind="badge", values=dict(tones))


def badges(tones: Mapping[str, Tone]) -> BadgeCell:
    return BadgeCell(kind="badge", values=dict(tones))


def flag(op: Literal["gt", "ge", "lt", "le", "eq", "ne"], value: float | str, tone: Tone, *, fill: bool = False, bold: bool = False) -> CellRule:
    return CellRule(when=Condition(op=op, value=value), format=CellStyle(tone=tone, fill=fill, bold=bold))


# parameters


def param(
    params: type[BaseModel],
    name: str,
    label: str,
    *,
    fmt: ValueFormat | None = None,
    step: float | None = None,
    low: float | None = None,
    high: float | None = None,
    sweep: Sequence[ParamValue] = (),
    options: Mapping[str, str] | None = None,
    control: Control | None = None,
    help: str | None = None,  # noqa: A002 -- the spec's name for it
) -> ParamFieldSpec:
    """The control of one field of `params`: its default, bounds, choices and help come from the field, and what only a
    person can say, its label, step and format, from here."""
    info = params.model_fields[name]
    kind, choices = _param_kind(info)
    bounds = _bounds(info)
    least, most = low if low is not None else bounds[0], high if high is not None else bounds[1]
    chosen: Control = control or ("toggle" if kind is bool else "select" if choices else "slider" if least is not None and most is not None else "number")
    labels = options or {}
    return ParamFieldSpec(
        name=name,
        label=label,
        control=chosen,
        help=help or info.description or label,
        default=cast("ParamValue", info.default),
        unit={"percent": "%", "bps": "bp", "currency": "$", "years": "yrs"}.get(fmt.kind) if fmt is not None else None,
        min=None if kind is bool else least,
        max=None if kind is bool else most,
        step=step,
        format=fmt,
        options=tuple(ParamOption(value=choice, label=labels.get(choice, humanize(choice))) for choice in choices),
        sweepable=bool(sweep),
        default_sweep_values=tuple(sweep),
    )


def _param_kind(info: FieldInfo) -> tuple[type, tuple[str, ...]]:
    annotation = _bare(info.annotation)[0]
    if get_origin(annotation) is Literal:
        return str, tuple(str(choice) for choice in get_args(annotation))
    return cast("type", annotation), ()


def _bounds(info: FieldInfo) -> tuple[float | None, float | None]:
    low: float | None = None
    high: float | None = None
    for item in info.metadata:
        low = cast("float | None", getattr(item, "ge", getattr(item, "gt", low)))
        high = cast("float | None", getattr(item, "le", getattr(item, "lt", high)))
    return low, high


# datasets from row classes


class _Marker(typing.Protocol):
    """A Trellis column marker, such as `Format`, which says how to show a value."""

    def to_wire(self) -> Mapping[str, object]: ...


_TYPES: dict[object, ColumnType] = {str: "string", int: "int", float: "float", bool: "bool", date: "date", datetime: "datetime"}
_UPPER = {"tey", "ytw", "ytm", "oas", "dts", "krd", "dv01", "naic", "rbc", "imr", "avr", "alm", "amt", "id", "mv", "te", "adv", "usd", "ltcg", "stcg", "aum", "roc"}
_DROPPED = {"usd", "pct", "bps", "pts"}


def humanize(name: str) -> str:
    """A column's or choice's name as words: `net_money_usd` is `Net money`, and `avg_tey` is `Avg TEY`."""
    words = name.split("_")
    if len(words) > 1 and words[-1] in _DROPPED:
        words = words[:-1]
    text = " ".join(word.upper() if word in _UPPER else word for word in words)
    return text[:1].upper() + text[1:]


def dataset(name: str, title: str, grain: str, row: type[BaseModel], *, key: Sequence[str], per_portfolio: bool = True) -> DatasetSpec:
    """The dataset whose rows `row` declares, with `portfolio_id` first unless it is not `per_portfolio`."""
    found = [_column(column, info) for column, info in row.model_fields.items()]
    if per_portfolio:
        found.insert(0, ColumnSpec(name="portfolio_id", label="Portfolio", dtype="string", role="identifier", description="The portfolio the row belongs to."))
        key = ("portfolio_id", *key)
    return DatasetSpec(name=name, title=title, grain=grain, key=tuple(key), columns=tuple(found))


def _column(name: str, info: FieldInfo) -> ColumnSpec:
    annotation, nullable, metadata = _bare(info.annotation)
    dtype = "string" if get_origin(annotation) is Literal else _TYPES[annotation]
    marks = [item for item in (*info.metadata, *metadata) if hasattr(item, "to_wire")]
    formats = [wire for wire in (cast("_Marker", item).to_wire() for item in marks) if "kind" in wire]
    role: ColumnRole = "identifier" if name.endswith("_id") else "measure" if dtype in {"int", "float"} and formats else "dimension"
    return ColumnSpec(
        name=name,
        label=info.title or humanize(name),
        dtype=dtype,
        role=role,
        nullable=nullable,
        format=layout_format(formats[0]) if formats else None,
        description=info.description or "",
    )


def _bare(annotation: object) -> tuple[object, bool, tuple[object, ...]]:
    """An annotation without its aliases, its `Annotated` and its `| None`."""
    nullable, metadata = False, tuple[object, ...]()
    while True:
        if isinstance(annotation, TypeAliasType):
            annotation = annotation.__value__
        elif get_origin(annotation) is Annotated:
            annotation, *extra = get_args(annotation)
            metadata = (*metadata, *(part for item in extra for part in (item.metadata if isinstance(item, FieldInfo) else (item,))))
        elif get_origin(annotation) in {Union, types.UnionType}:
            nullable = True
            [annotation] = [member for member in get_args(annotation) if member is not types.NoneType]
        else:
            return annotation, nullable, metadata


def layout_format(wire: Mapping[str, object]) -> LayoutFormat:
    """What a column's `basis.format` reads as in a layout, as Parallax's own `layout_format_of` maps it."""
    decimals = cast("int | None", wire.get("decimals"))
    match wire["kind"]:
        case "money":
            return LayoutFormat(decimals=2 if decimals is None else decimals)
        case "pct":
            return LayoutFormat(percent=True, decimals=decimals)
        case "bps":
            return LayoutFormat(bps=True, decimals=decimals)
        case "price32":
            steps: dict[object, Literal["thirty_seconds", "halves", "quarters", "eighths"]] = {
                None: "thirty_seconds",
                "32nd": "thirty_seconds",
                "half": "halves",
                "quarter": "quarters",
                "eighth": "eighths",
            }
            return LayoutFormat(thirty_seconds=steps[wire.get("step")])
        case _:
            return LayoutFormat(decimals=decimals)


# panels: every layout's headers and measures take their dataset's labels, so a view names a column once


class Panels:
    """Builds the panels of one model over its datasets, filling in what a layout can take from them."""

    def __init__(self, datasets: Iterable[DatasetSpec]) -> None:
        self._datasets = {found.name: found for found in datasets}

    def chart(self, id: str, title: str, dataset: str, layout: Layout, **more: typing.Unpack[_LaidOutOptions]) -> ChartPanelSpec:  # noqa: A002
        return ChartPanelSpec(id=id, title=title, dataset=dataset, layout=self._labelled(dataset, layout), **self._options(dataset, more))

    def pivot(self, id: str, title: str, dataset: str, layout: Layout, **more: typing.Unpack[_LaidOutOptions]) -> PivotPanelSpec:  # noqa: A002
        return PivotPanelSpec(id=id, title=title, dataset=dataset, layout=self._labelled(dataset, layout), **self._options(dataset, more))

    def grid(self, id: str, title: str, dataset: str, layout: Layout, *, row_key: str | None = None, **more: typing.Unpack[_LaidOutOptions]) -> GridPanelSpec:  # noqa: A002
        return GridPanelSpec(id=id, title=title, dataset=dataset, layout=self._labelled(dataset, layout), row_key=row_key, **self._options(dataset, more))

    def compliance(
        self,
        *,
        id: str = "compliance",  # noqa: A002
        title: str = "Rule checks",
        subtitle: str = "",
        span: int = 12,
        display: Literal["table", "cards"] = "table",
    ) -> CompliancePanelSpec:
        return CompliancePanelSpec(id=id, title=title, subtitle=subtitle, dataset="compliance", span=span, height="lg", display=display)

    def labelled(self, dataset: str, layout: Layout) -> Layout:
        """`layout` with the headers and measure names of `dataset`, for a layout outside a panel."""
        return self._labelled(dataset, layout)

    def _options(self, dataset: str, more: _LaidOutOptions) -> dict[str, typing.Any]:
        found: dict[str, typing.Any] = dict(more)
        if "variants" in more:
            found["variants"] = tuple(LayoutVariant(id=_slug(label), label=label, layout=self._labelled(dataset, layout)) for label, layout in more["variants"].items())
        return found

    def _labelled(self, name: str, layout: Layout) -> Layout:
        if name not in self._datasets:
            return layout  # the validator names the missing dataset
        spec = self._datasets[name]
        labels = {column.name: column.label for column in spec.columns}
        measures = tuple(self._titled(measure, labels) for measure in layout.measures)
        used = dict.fromkeys(column for place, column in layout.references() if place not in {"measures", "formats", "titles"})
        if layout.chart is not None:
            used |= dict.fromkeys(layout.chart.columns())
        titles = {column: labels[column] for column in used if column in labels}
        return layout.model_copy(update={"measures": measures, "titles": titles | layout.titles})

    @staticmethod
    def _titled(measure: Measure, labels: Mapping[str, str]) -> Measure:
        if measure.title is not None or measure.column is None or measure.column not in labels:
            return measure
        return measure.model_copy(update={"title": labels[measure.column]})


class _LaidOutOptions(typing.TypedDict, total=False):
    subtitle: str
    span: int
    height: Literal["sm", "md", "lg", "xl"]
    variants: Mapping[str, Layout]
    layout_label: str
    cross_filter_column: str
    empty_message: str


def _slug(label: str) -> str:
    return "_".join("".join(char if char.isalnum() else " " for char in label.lower()).split())


def tab(id: str, title: str, description: str, *panels: PanelSpec) -> ViewTabSpec:  # noqa: A002
    return ViewTabSpec(id=id, title=title, description=description, panels=panels)


def plan_panel(id: str, title: str, dataset: str, *, wave: str, resource: str, before: str, taken: str, after: str, subtitle: str = "", span: int = 12) -> PlanPanelSpec:  # noqa: A002
    return PlanPanelSpec(
        id=id,
        title=title,
        subtitle=subtitle,
        dataset=dataset,
        span=span,
        height="lg",
        wave_column=wave,
        resource_column=resource,
        before_column=before,
        taken_column=taken,
        after_column=after,
    )


# headline numbers and sweep axes


def kpi(
    key: str,
    label: str,
    fmt: ValueFormat,
    good: GoodDirection = "neutral",
    *,
    rollup: Rollup | None = None,
    weight: str | None = None,
    reference: Reference | None = None,
    group: bool = False,
    help: str = "",  # noqa: A002
) -> KpiSpec:
    """A headline card. A dollar amount adds up across portfolios; anything else averages, weighted when `weight` is given."""
    how: Rollup = rollup or ("weighted_mean" if weight is not None else "sum" if fmt.kind in {"currency", "integer"} else "mean")
    return KpiSpec(key=key, label=label, format=fmt, good=good, rollup=how, weight=weight, reference=reference, source="group_metrics" if group else "metrics", help=help)


def axis(metric: str, label: str, fmt: ValueFormat, good: GoodDirection = "neutral", *, rollup: Rollup | None = None, weight: str | None = None) -> MetricAxis:
    how: Rollup = rollup or ("weighted_mean" if weight is not None else "sum" if fmt.kind in {"currency", "integer"} else "mean")
    return MetricAxis(metric=metric, label=label, format=fmt, good=good, rollup=how, weight=weight)


def limit_param(key: str, label: str, comparison: Literal["at_most", "at_least", "equal"] = "at_most") -> Reference:
    return Reference(source="param", key=key, label=label, comparison=comparison)


def limit_metric(key: str, label: str, comparison: Literal["at_most", "at_least", "equal"] = "equal") -> Reference:
    return Reference(source="metric", key=key, label=label, comparison=comparison)


def limit_value(value: float, label: str, comparison: Literal["at_most", "at_least", "equal"] = "at_most") -> Reference:
    return Reference(source="value", value=value, label=label, comparison=comparison)
