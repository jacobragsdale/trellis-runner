"""`validate_view_spec`: every metric, param, preset, dataset, column and rule a `ViewSpec` names must exist in the model
and in the datasets it yields, and be of a kind the panel can draw. It reports everything wrong at once.

It reads the model through pydantic and the sample datasets through the Arrow methods they have, so it stays pure: the
standard library and pydantic."""

import json
import types
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from typing import Any, Literal, Protocol, TypeAliasType, Union, get_args, get_origin

from pydantic import BaseModel, ValidationError
from pydantic.fields import FieldInfo

from trellis_studio.views import fit
from trellis_studio.views.builders import TREE, layout_format
from trellis_studio.views.layout import GROUPED_KINDS, BadgeCell, BarCell, ChartSettings, Filter, HeatCell, Layout, LayoutFormat, ListedOrder, SparklineCell
from trellis_studio.views.spec import (
    ChartPanelSpec,
    ColumnSpec,
    CompliancePanelSpec,
    DatasetSpec,
    GridPanelSpec,
    MetricAxis,
    PanelSpec,
    ParamFieldSpec,
    PivotPanelSpec,
    PlanPanelSpec,
    ViewSpec,
    ViewTabSpec,
)

NUMERIC = frozenset({"int", "float"})
ORDERED = frozenset({"int", "float", "date", "datetime"})
MAX_GROUPS = 2_000
COLOURS = 8
"""How many series a chart tells apart: any more are all drawn in the grey of its last colour."""
MAX_SERIES = 400
"""The most groups and series Parallax draws in a grouped chart; past them it draws a message instead."""
SIDES = {"buy_only": {"Buy"}, "sell_only": {"Sell"}, "mixed": {"Buy", "Sell"}}


class ArrowTable(Protocol):
    """What this reads of a `pyarrow.Table`."""

    @property
    def schema(self) -> Any: ...  # noqa: ANN401 -- pyarrow has no types
    @property
    def num_rows(self) -> int: ...
    def column(self, i: Any) -> Any: ...  # noqa: ANN401


class ViewSpecError(ValueError):
    """A spec that does not match its model. `problems` holds each thing wrong."""

    def __init__(self, model_id: str, problems: Sequence[str]) -> None:
        self.problems = tuple(problems)
        super().__init__(f"{model_id}'s view spec does not match its model:\n" + "\n".join(f"  - {problem}" for problem in problems))


def validate_view_spec(model: object, spec: ViewSpec, sample_datasets: Mapping[str, ArrowTable]) -> None:
    """Raise `ViewSpecError`, listing every mismatch, unless `spec` fits `model`, its `model.py` module, and
    `sample_datasets`, what its `build_analysis_datasets` returned for a run."""
    if problems := list(view_spec_problems(model, spec, sample_datasets)):
        raise ViewSpecError(spec.model_id, problems)


def view_spec_problems(model: object, spec: ViewSpec, sample_datasets: Mapping[str, ArrowTable]) -> Iterator[str]:
    yield from _capabilities(model, spec)
    yield from _params(model, spec)
    yield from _presets(model, spec)
    metrics, group_metrics = _fields(model, "Metrics"), _fields(model, "GroupMetrics")
    yield from _kpis(spec, metrics, group_metrics)
    yield from _units(spec)
    yield from _colours(spec)
    yield from _datasets(spec, sample_datasets)
    for tab in spec.views:
        yield from _tab(tab, spec, sample_datasets)
    yield from _repeated("panel", [panel.id for tab in spec.views for panel in tab.panels])
    yield from _repeated("tab", [tab.id for tab in spec.views])
    yield from _sweep(spec, metrics)
    yield from _diff(spec, metrics, sample_datasets)
    yield from _blotter(spec, sample_datasets)


def _fields(model: object, name: str) -> set[str]:
    found = getattr(model, name, None)
    return set(found.model_fields) if isinstance(found, type) and issubclass(found, BaseModel) else set()


def _repeated(what: str, names: Sequence[str]) -> Iterator[str]:
    yield from (f"{what} {name!r} appears {count} times: each needs its own id" for name, count in Counter(names).items() if count > 1)


# identity


def _capabilities(model: object, spec: ViewSpec) -> Iterator[str]:
    package = getattr(model, "__name__", "").split(".")
    if len(package) > 1 and package[-1] == "model" and package[-2] != spec.model_id:
        yield f"model_id is {spec.model_id!r}, and the model is in {package[-2]!r}"
    for claim, hook in (("uses_plan", "plan"), ("uses_state", "initial_state")):
        if getattr(spec, claim) != callable(getattr(model, hook, None)):
            yield f"{claim} is {getattr(spec, claim)}, and the model {'has' if callable(getattr(model, hook, None)) else 'has no'} {hook} hook"


# parameters


def _params(model: object, spec: ViewSpec) -> Iterator[str]:
    declared: dict[str, FieldInfo] = dict(model.Params.model_fields) if hasattr(model, "Params") else {}  # ty: ignore[missing-attribute]
    shown = [field.name for group in spec.params_ui for field in group.fields]
    yield from _repeated("param field", shown)
    yield from _repeated("param group", [group.id for group in spec.params_ui])
    if hidden := sorted(set(declared) - set(shown)):
        yield f"params_ui leaves out {hidden}: a user could not set them"
    for field in spec.param_fields().values():
        if field.name not in declared:
            yield f"params_ui names {field.name!r}, which is not a field of Params"
            continue
        yield from _param_field(model, field, declared[field.name])


def _param_field(model: object, field: ParamFieldSpec, info: FieldInfo) -> Iterator[str]:
    where = f"param {field.name}"
    if field.default != info.default:
        yield f"{where}: its default is {field.default!r}, and Params says {info.default!r}"
    bare, choices = _choices(info.annotation)
    expected = {"toggle"} if bare is bool else {"select"} if choices else {"slider", "number"}
    if field.control not in expected:
        yield f"{where}: a {field.control} control does not fit it; use {' or '.join(sorted(expected))}"
    if [option.value for option in field.options] != list(choices):
        yield f"{where}: its options are {[option.value for option in field.options]}, and Params allows {list(choices)}"
    if field.control == "slider" and (field.min is None or field.max is None or field.step is None):
        yield f"{where}: a slider needs min, max and step"
    if field.min is not None and field.max is not None and isinstance(field.default, int | float) and not field.min <= field.default <= field.max:
        yield f"{where}: its default {field.default} is outside {field.min} to {field.max}"
    for value in dict.fromkeys((field.min, field.max)):
        if value is not None and (why := _refused(model, {field.name: int(value) if bare is int else value})) is not None:
            yield f"{where}: its control reaches {value}, which Params refuses: {why}"
    if field.sweepable != bool(field.default_sweep_values):
        yield f"{where}: a sweepable field gives default_sweep_values, and no other does"
    if field.sweepable and len(field.default_sweep_values) < 3 and not choices and bare is not bool:
        yield f"{where}: a sweep of a number needs at least three values to draw a frontier"
    for value in field.default_sweep_values:
        if (why := _refused(model, {field.name: value})) is not None:
            yield f"{where}: Params refuses its sweep value {value!r}: {why}"


def _choices(annotation: object) -> tuple[object, tuple[str, ...]]:
    while isinstance(annotation, TypeAliasType):
        annotation = annotation.__value__
    if get_origin(annotation) in {Union, types.UnionType}:
        annotation = next(member for member in get_args(annotation) if member is not types.NoneType)
    if get_origin(annotation) is Literal:
        return str, tuple(str(choice) for choice in get_args(annotation))
    return annotation, ()


def _refused(model: object, changes: Mapping[str, object]) -> str | None:
    """Why the model's `Params` refuses its defaults with `changes`, or None."""
    params: Any = model.Params  # ty: ignore[missing-attribute]
    try:
        params.model_validate_json(json.dumps(params().model_dump(mode="json") | dict(changes)))
    except ValidationError as error:
        return "; ".join(item["msg"] for item in error.errors())
    return None


def _presets(model: object, spec: ViewSpec) -> Iterator[str]:
    yield from _repeated("preset", [preset.id for preset in spec.presets])
    if spec.presets[0].id != "default" or spec.presets[0].params:
        yield "the first preset is `default`, which changes no param"
    if len(spec.presets) < 3:
        yield "a model offers its default and at least two curated presets"
    for preset in spec.presets:
        if unknown := sorted(set(preset.params) - _fields(model, "Params")):
            yield f"preset {preset.id} sets {unknown}, which are not fields of Params"
        elif (why := _refused(model, preset.params)) is not None:
            yield f"preset {preset.id}: Params refuses it: {why}"


# headline numbers


def _kpis(spec: ViewSpec, metrics: set[str], group_metrics: set[str]) -> Iterator[str]:
    yield from _repeated("KPI", [f"{kpi.source}.{kpi.key}" for kpi in spec.kpis])
    for kpi in spec.kpis:
        known, what = (metrics, "Metrics") if kpi.source == "metrics" else (group_metrics, "GroupMetrics")
        yield from (f"KPI {kpi.key}: {name!r} is not a field of {what}" for name in (kpi.key, kpi.weight) if name is not None and name not in known)
        if (reference := kpi.reference) is None or reference.key is None:
            continue
        if reference.source == "metric" and reference.key not in known:
            yield f"KPI {kpi.key}: its reference {reference.key!r} is not a field of {what}"
        if reference.source == "param" and reference.key not in spec.param_fields():
            yield f"KPI {kpi.key}: its reference {reference.key!r} is not a param"


def _units(spec: ViewSpec) -> Iterator[str]:
    """A metric reads in one unit wherever it is shown: a yield of 4.58% on its card is never 458 bp in a comparison."""
    shown: dict[str, dict[str, list[str]]] = {}
    places = [
        *((kpi.key, kpi.format, "the KPIs") for kpi in spec.kpis if kpi.source == "metrics"),
        *((axis.metric, axis.format, "the sweep") for axis in (spec.sweep.x, spec.sweep.y, *spec.sweep.table_metrics)),
        *((axis.metric, axis.format, "the diff") for axis in spec.diff.headline_metrics),
    ]
    metrics = {metric: form for metric, form, _ in places}
    for dataset in spec.datasets:
        for column in dataset.columns:
            if (form := metrics.get(column.name)) is not None and (column.format or LayoutFormat()).bps is not (True if form.kind == "bps" else None):
                yield f"{column.name} reads as {form.kind} among the metrics, and in {dataset.name} does not: give its field there the same unit"
    for metric, form, place in places:
        unit = (f"{form.kind}, changing in {form.change_in}" if form.kind == "percent" else form.kind) + (", signed" if form.signed else "")
        shown.setdefault(metric, {}).setdefault(unit, []).append(place)
    for metric, units in shown.items():
        if len(units) > 1:
            yield f"{metric} reads in more than one unit: {'; '.join(f'{unit} in {" and ".join(dict.fromkeys(found))}' for unit, found in units.items())}"


def _axis(axis: MetricAxis, metrics: set[str], where: str) -> Iterator[str]:
    yield from (f"{where}: {name!r} is not a field of Metrics" for name in (axis.metric, axis.weight) if name is not None and name not in metrics)


# datasets


def _datasets(spec: ViewSpec, samples: Mapping[str, ArrowTable]) -> Iterator[str]:
    names = [dataset.name for dataset in spec.datasets]
    yield from _repeated("dataset", names)
    if missing := sorted(set(names) - set(samples)):
        yield f"the spec declares datasets {missing}, which build_analysis_datasets did not return"
    if extra := sorted(set(samples) - set(names)):
        yield f"build_analysis_datasets returned {extra}, which the spec does not declare"
    yield from (f"every model yields a {name} dataset" for name in ("proposals", "compliance") if name not in names)
    for dataset in spec.datasets:
        if missing := [name for name in dataset.key if dataset.column(name) is None]:
            yield f"dataset {dataset.name}: its key names {missing}, which are not its columns"
        elif dataset.name in samples:
            yield from _dataset(dataset, samples[dataset.name])


def _dataset(dataset: DatasetSpec, sample: ArrowTable) -> Iterator[str]:
    where = f"dataset {dataset.name}"
    fields = {field.name: field for field in sample.schema}
    declared = [column.name for column in dataset.columns]
    if list(fields) != declared:
        yield f"{where}: its columns are {list(fields)}, and the spec says {declared}"
        return
    if not sample.num_rows:
        yield f"{where}: the sample has no rows, so nothing about it could be checked"
        return
    for column in dataset.columns:
        field = fields[column.name]
        if (found := arrow_kind(str(field.type))) != column.dtype:
            yield f"{where}.{column.name}: it is {field.type}, and the spec says {column.dtype}"
        wire = (field.metadata or {}).get(b"basis.format")
        declared_format = layout_format(json.loads(wire)) if wire is not None else None
        if declared_format != column.format:
            yield f"{where}.{column.name}: its basis.format reads {declared_format}, and the spec says {column.format}"
        if found == "string" and not str(field.type).startswith("dictionary") and column.role == "dimension":
            yield f"{where}.{column.name}: a dimension is dictionary-encoded, so repeated text travels once"
        if not column.nullable and sample.column(column.name).null_count:
            yield f"{where}.{column.name}: it holds nulls, and the spec says it does not"
    keys = Counter(zip(*(sample.column(name).to_pylist() for name in dataset.key), strict=True))
    if shared := [key for key, count in keys.items() if count > 1]:
        yield f"{where}: {len(shared)} keys repeat, such as {shared[0]}"


def arrow_kind(arrow: str) -> str:
    """The spec's name for an Arrow type, from how the type writes itself."""
    if arrow.startswith("dictionary") or arrow in {"string", "large_string", "string_view"}:
        return "string"
    if arrow.startswith("timestamp"):
        return "datetime"
    if arrow.startswith("date"):
        return "date"
    return {"double": "float", "float": "float", "bool": "bool"}.get(arrow, "int" if arrow.startswith(("int", "uint")) else arrow)


# panels


def _tab(tab: ViewTabSpec, spec: ViewSpec, samples: Mapping[str, ArrowTable]) -> Iterator[str]:
    for panel in tab.panels:
        where = f"{tab.id}.{panel.id}"
        dataset = spec.dataset(panel.dataset)
        if dataset is None:
            yield f"{where}: there is no dataset {panel.dataset!r}"
            continue
        match panel:
            case CompliancePanelSpec() | PlanPanelSpec():
                if missing := [name for name in panel.columns() if dataset.column(name) is None]:
                    yield f"{where}: {panel.dataset} has no columns {missing}"
                if isinstance(panel, PlanPanelSpec) and not spec.uses_plan:
                    yield f"{where}: a plan panel shows a model's plan, and this one has none"
            case ChartPanelSpec() | PivotPanelSpec() | GridPanelSpec():
                for name, layout in panel.layouts():
                    yield from check_layout(f"{where}.{name}", layout, dataset, samples.get(panel.dataset))
                yield from _cross_filter(where, panel, tab, spec, dataset)
                if (sample := samples.get(panel.dataset)) is not None:
                    yield from _plots(where, panel, dataset, sample) if isinstance(panel, ChartPanelSpec) else _fits(where, panel, dataset, sample)
                if isinstance(panel, GridPanelSpec) and panel.row_key is not None and dataset.column(panel.row_key) is None:
                    yield f"{where}: {panel.dataset} has no column {panel.row_key!r} to key its rows by"


def _cross_filter(where: str, panel: ChartPanelSpec | PivotPanelSpec | GridPanelSpec, tab: ViewTabSpec, spec: ViewSpec, dataset: DatasetSpec) -> Iterator[str]:
    if (column := panel.cross_filter_column) is None:
        return
    if dataset.column(column) is None:
        yield f"{where}: it cross-filters by {column!r}, which {panel.dataset} does not have"
        return
    others = [other for other in tab.panels if other.id != panel.id and _has(spec, other, column)]
    if not others:
        yield f"{where}: it cross-filters by {column!r}, and no other panel of the tab has that column"
    layout, chart = panel.layout, panel.layout.chart
    if isinstance(panel, GridPanelSpec):
        # Parallax names a clicked row by a column it shows, so one that is hidden makes every click do nothing
        chosen = set.intersection(*({*shown.columns, *shown.pinned} if shown.columns else {column.name for column in dataset.columns} for _, shown in panel.layouts()))
    elif chart is None or chart.kind in GROUPED_KINDS:
        chosen = {*layout.group_by, *layout.split_by}
    else:
        chosen = {chart.id, chart.series, chart.x if chart.kind in {"line", "area"} else None}
    if column not in chosen:
        yield f"{where}: a click there chooses {sorted(name for name in chosen if name is not None)}, never {column!r}"


def _has(spec: ViewSpec, panel: PanelSpec, column: str) -> bool:
    dataset = spec.dataset(panel.dataset)
    return dataset is not None and dataset.column(column) is not None


def _plots(where: str, panel: ChartPanelSpec, dataset: DatasetSpec, sample: ArrowTable) -> Iterator[str]:
    """What a chart cannot tell apart, having no more colours, and the names it cuts."""
    known = {column.name for column in dataset.columns}
    for name, layout in panel.layouts():
        chart = layout.chart
        if chart is None or not {name for _, name in layout.references()} <= known:
            continue
        used = {*layout.group_by, *layout.split_by, *(one.column for one in layout.filters), *([] if chart.series is None else [chart.series])}
        kept = [row for row in _rows(sample, sorted(used)) if all(_keeps(row, one) for one in layout.filters)]

        def texts(column: str, kept: Sequence[Mapping[str, Any]] = kept) -> list[str]:
            return sorted({str(row[column]) for row in kept if row[column] is not None})

        hued = _coloured_by(layout)
        if hued is not None and chart.kind != "pie" and len(found := texts(hued)) > COLOURS:
            yield f"{where}.{name}: {hued} has {len(found)} values and a chart {COLOURS} colours: draw them as a heatmap, or colour by something coarser"
        if chart.kind not in {"bar", "waterfall", "heatmap"} or layout.top_n is not None:
            continue
        groups = texts(layout.group_by[0])
        if chart.kind == "heatmap":
            rows = texts(layout.split_by[0])
            cut = fit.beside(rows, panel.span, kind="heatmap")
            side = min(fit.room(panel.span) / 3, max((len(row) * fit.LABEL for row in rows), default=0) + fit.LABEL_GAP)
            cut += fit.beneath(groups, fit.room(panel.span) - side)
        elif chart.horizontal:
            cut = fit.beside(groups, panel.span, kind="bar")
        else:
            cut = fit.beneath([*groups, *(["Total"] if chart.kind == "waterfall" else [])], fit.room(panel.span) - fit.AXIS)
        if cut:
            yield f"{where}.{name}: cuts {cut[:3]} short in a card of {panel.span} columns: widen it, or shorten the names"


def _rows(sample: ArrowTable, names: Sequence[str]) -> list[dict[str, Any]]:
    return [dict(zip(names, values, strict=True)) for values in zip(*(sample.column(name).to_pylist() for name in names), strict=True)]


def _keeps(row: Mapping[str, Any], one: Filter) -> bool:
    """Whether a layout's own filter keeps a row, for the filters a builder writes: what is not one value."""
    return one.op != "ne" or bool(row[one.column] != one.value)


def _coloured_by(layout: Layout) -> str | None:
    """The column whose values a chart tells apart by colour; None for one of several measures, or a heatmap."""
    match layout.chart:
        case ChartSettings(kind="bar") if layout.split_by:
            return layout.split_by[0]
        case ChartSettings(kind="pie"):
            return layout.group_by[0]
        case ChartSettings(series=str(series)):
            return series
        case _:
            return None


def _colours(spec: ViewSpec) -> Iterator[str]:
    """A name keeps its colour from chart to chart, which it does while each gives its column the same order."""
    orders: dict[str, dict[str, list[str]]] = {}
    for tab in spec.views:
        for panel in tab.panels:
            for name, layout in panel.layouts() if isinstance(panel, ChartPanelSpec) else ():
                if (column := _coloured_by(layout)) is not None:
                    order = (layout.orders or {}).get(column)
                    found = "by size" if order is None and layout.group_sort.by != "key" else str(order)
                    orders.setdefault(column, {}).setdefault(found, []).append(f"{tab.id}.{panel.id}.{name}")
    for column, places in orders.items():
        if len(places) > 1:
            yield f"{column} is coloured in more than one order, so its values change colour: {'; '.join(' and '.join(found) for found in places.values())}"


def _fits(where: str, panel: PivotPanelSpec | GridPanelSpec, dataset: DatasetSpec, sample: ArrowTable) -> Iterator[str]:
    """What the panel's first look cuts off, or pushes past the edge of its card, on the screen the studio is laid out for."""
    layout, columns = panel.layout, {column.name: column for column in dataset.columns}
    if not {name for _, name in layout.references()} <= columns.keys():
        return  # a missing column has its own complaint
    if isinstance(panel, PivotPanelSpec):
        widths, cut = _pivot_widths(layout, columns, sample)
    else:
        widths, cut = _grid_widths(layout, columns, sample)
    yield from (f"{where}: {complaint}" for complaint in cut)
    across, room = sum(widths.values()), fit.room(panel.span, pivot=isinstance(panel, PivotPanelSpec))
    if across > room:
        each = ", ".join(f"{name} {width}" for name, width in widths.items())
        yield f"{where}: its columns are {across}px across and its card shows {room}px of them at {fit.SCREEN}px: drop, shorten or abbreviate some ({each})"


def _grid_widths(layout: Layout, columns: Mapping[str, ColumnSpec], sample: ArrowTable) -> tuple[dict[str, int], list[str]]:
    widths, cut, sorts = dict[str, int](), list[str](), [sort.column for sort in layout.sort]
    totals = {total.column for total in layout.totals}
    for name in dict.fromkeys((*layout.pinned, *layout.columns)):
        texts = _texts(sample, columns[name], layout.formats.get(name, columns[name].format), adds=name in totals)
        needs = max((fit.held(text, badge=isinstance((layout.cells or {}).get(name), BadgeCell)) for text in texts), default=0)
        fitted = fit.titled(layout.titles.get(name, name), pinned=name in layout.pinned) + fit.FITTED
        widths[name] = layout.column_widths.get(name, min(fit.WIDEST, max(needs, fitted)))
        if (name in layout.column_widths or columns[name].dtype != "string" or columns[name].role == "identifier") and needs > widths[name]:
            cut.append(f"{name} is {widths[name]}px, and {max(texts, key=len)!r} needs {needs}px")
        if (title := fit.titled(layout.titles.get(name, name), pinned=name in layout.pinned, sorts=len(sorts) if name in sorts else 0)) > widths[name]:
            cut.append(f"{name} is {widths[name]}px, and its title needs {title}px: give it one in `widths`, or a shorter title")
    return widths, cut


def _pivot_widths(layout: Layout, columns: Mapping[str, ColumnSpec], sample: ArrowTable) -> tuple[dict[str, int], list[str]]:
    widths, cut = {"the groups": layout.column_widths.get(TREE, 260)}, list[str]()
    labels = [(depth, str(value)) for depth, name in enumerate(layout.group_by) for value in _values(sample, name)]
    if (needs := fit.tree([layout.titles.get(name, name) for name in layout.group_by], labels)) > widths["the groups"]:
        cut.append(f"its groups' column is {widths['the groups']}px, and {max(labels, key=lambda one: len(one[1]) + 2 * one[0])[1]!r} or its heading needs {needs}px")
    splits = [*(str(value) for value in _values(sample, layout.split_by[0])), "Total"] if layout.split_by else [""]
    for place, measure in enumerate(layout.measures):
        width = measure.width or 140
        needs = max(fit.titled(f"{split} | {measure.title}" if split else measure.title or "") for split in splits)
        if measure.column is not None and measure.aggregate not in {"count", "distinct_count"}:
            texts = _texts(sample, columns[measure.column], measure.format or columns[measure.column].format, adds=measure.aggregate == "sum")
            needs = max(needs, *(fit.held(text) for text in texts))
        if needs > width:
            cut.append(f"{measure.title} is {width}px, and needs {needs}px")
        widths |= {f"{split} | {measure.title} ({place})" if split else f"{measure.title} ({place})": width for split in splits}
    return widths, cut


def _texts(sample: ArrowTable, column: ColumnSpec, form: LayoutFormat | None, *, adds: bool) -> list[str]:
    """What a column writes in its cells: every text, or the numbers at its ends, with what they add up to where it is totalled."""
    values: list[Any] = [value for value in sample.column(column.name).to_pylist() if value is not None]
    if column.dtype not in NUMERIC:
        return ["2026-10-16"] if column.dtype in {"date", "datetime"} else sorted({str(value) for value in values})
    found = [min(values), max(values)] if values else []
    whole = LayoutFormat(decimals=0) if column.dtype == "int" and form is None else form
    return [fit.written(value, whole) for value in ([*found, sum(values)] if adds else found)]


def check_layout(where: str, layout: Layout, dataset: DatasetSpec, sample: ArrowTable | None) -> Iterator[str]:
    """What stops `layout` from drawing `dataset`: a column it lacks, or one of the wrong type for its place."""
    missing = sorted({f"{place} names {name!r}" for place, name in layout.references() if dataset.column(name) is None})
    if missing:
        yield f"{where}: {dataset.name} has no such column: {'; '.join(missing)}"
        return
    columns = {column.name: column for column in dataset.columns}
    yield from _measure_types(where, layout, columns)
    yield from _cell_types(where, layout, columns, sample)
    yield from _chart_types(where, layout, columns, sample)
    for name, order in (layout.orders or {}).items():
        if columns[name].dtype != "string":
            yield f"{where}: orders are for text, and {name} is {columns[name].dtype}"
        elif isinstance(order, ListedOrder) and sample is not None and (unlisted := _values(sample, name) - set(order.values)):
            yield f"{where}: the order of {name} leaves out {sorted(map(str, unlisted))}"


def _measure_types(where: str, layout: Layout, columns: Mapping[str, ColumnSpec]) -> Iterator[str]:
    for measure in (*layout.measures, *layout.totals):
        if measure.aggregate in {"count", "count_all", "distinct_count", "first", "last", "min", "max"} or measure.column is None:
            continue
        for name in (measure.column, measure.weight):
            if name is not None and columns[name].dtype not in NUMERIC:
                yield f"{where}: {measure.aggregate} needs numbers, and {name} is {columns[name].dtype}"


def _cell_types(where: str, layout: Layout, columns: Mapping[str, ColumnSpec], sample: ArrowTable | None) -> Iterator[str]:
    for name, cell in (layout.cells or {}).items():
        numeric = columns[name].dtype in NUMERIC
        if isinstance(cell, BarCell | HeatCell) and not numeric:
            yield f"{where}: a {cell.kind} cell draws a number, and {name} is {columns[name].dtype}"
        if isinstance(cell, BadgeCell | SparklineCell) and columns[name].dtype != "string":
            yield f"{where}: a {cell.kind} cell draws text, and {name} is {columns[name].dtype}"
        if isinstance(cell, BadgeCell) and sample is not None and (plain := _values(sample, name) - set(cell.values)):
            yield f"{where}: the badges of {name} give no tone to {sorted(map(str, plain))}"
    if layout.columns and (off := [name for name in (*(layout.cells or {}), *(layout.rules or {})) if name not in (*layout.columns, *layout.pinned)]):
        yield f"{where}: it styles {off}, which it does not show"


def _chart_types(where: str, layout: Layout, columns: Mapping[str, ColumnSpec], sample: ArrowTable | None) -> Iterator[str]:
    if (chart := layout.chart) is None:
        return
    for name in (*chart.y, *chart.y_right, *(item for item in (chart.size, chart.fit) if item is not None)):
        if columns[name].dtype not in NUMERIC:
            yield f"{where}: it plots {name}, which is {columns[name].dtype}"
    if chart.kind in {"scatter", "histogram"} and columns[chart.x].dtype not in ORDERED:
        yield f"{where}: a {chart.kind} spaces {chart.x} by value, and it is {columns[chart.x].dtype}"
    if chart.axis == "tenor" and (not chart.x or columns[chart.x].dtype != "string"):
        yield f"{where}: a tenor axis reads tenors such as 10Y from text"
    if sample is None or chart.kind not in GROUPED_KINDS:
        return
    groups = len(set(zip(*(sample.column(name).to_pylist() for name in layout.group_by), strict=True)))
    series = len(set(zip(*(sample.column(name).to_pylist() for name in layout.split_by), strict=True))) if layout.split_by else 1
    if groups > MAX_GROUPS and layout.top_n is None:
        yield f"{where}: it would draw {groups} groups, and Parallax draws at most {MAX_GROUPS}: group by a coarser column, or set top_n"
    if series * len(layout.measures) > MAX_SERIES:
        yield f"{where}: it would draw {series * len(layout.measures)} series, and Parallax draws at most {MAX_SERIES}"


def _values(sample: ArrowTable, column: str) -> set[object]:
    return {value for value in sample.column(column).unique().to_pylist() if value is not None}


# sweeps, diffs and orders


def _sweep(spec: ViewSpec, metrics: set[str]) -> Iterator[str]:
    sweep, field = spec.sweep, spec.param_fields().get(spec.sweep.default_param)
    if field is None or not field.sweepable:
        yield f"sweep: its default param {sweep.default_param!r} is not a sweepable field of params_ui"
    for axis in (sweep.x, sweep.y, *sweep.table_metrics):
        yield from _axis(axis, metrics, "sweep")
    if sweep.x.metric == sweep.y.metric:
        yield f"sweep: both axes are {sweep.x.metric}, which trades off nothing"
    if absent := {sweep.x.metric, sweep.y.metric} - {axis.metric for axis in sweep.table_metrics}:
        yield f"sweep: its table leaves out {sorted(absent)}, which its chart plots"


def _diff(spec: ViewSpec, metrics: set[str], samples: Mapping[str, ArrowTable]) -> Iterator[str]:
    diff = spec.diff
    for axis in diff.headline_metrics:
        yield from _axis(axis, metrics, "diff")
    if (breakdown := spec.dataset(diff.breakdown_dataset)) is None:
        yield f"diff: there is no dataset {diff.breakdown_dataset!r}"
    else:
        if breakdown.column(diff.dimension_column) is None:
            yield f"diff: {breakdown.name} has no column {diff.dimension_column!r}"
        if (metric := breakdown.column(diff.metric_column)) is None or metric.dtype not in NUMERIC:
            yield f"diff: {diff.metric_column!r} is not a number of {breakdown.name}"
        if diff.before_after_layout.chart is None:
            yield "diff: its before and after layout draws no chart"
        yield from check_layout("diff.before_after_layout", diff.before_after_layout, breakdown, samples.get(breakdown.name))
    if (trades := spec.dataset(diff.trade_dataset)) is None:
        yield f"diff: there is no dataset {diff.trade_dataset!r}"
    elif missing := [name for name in (*diff.trade_key, *diff.trade_diff_columns) if trades.column(name) is None]:
        yield f"diff: {trades.name} has no columns {missing}"
    elif trades.name in samples:
        keys = Counter(zip(*(samples[trades.name].column(name).to_pylist() for name in diff.trade_key), strict=True))
        if any(count > 1 for count in keys.values()):
            yield f"diff: trade_key {diff.trade_key} does not tell every trade apart"


def _blotter(spec: ViewSpec, samples: Mapping[str, ArrowTable]) -> Iterator[str]:
    blotter = spec.blotter
    if set(blotter.allowed_sides) != SIDES[spec.direction]:
        yield f"blotter: a {spec.direction} model allows {sorted(SIDES[spec.direction])}, not {sorted(blotter.allowed_sides)}"
    if (dataset := spec.dataset(blotter.dataset)) is None:
        yield f"blotter: there is no dataset {blotter.dataset!r}"
        return
    needed = ("proposal_id", "side", "bond_id", "face_usd", "limit_price", "net_money_usd", *(column.column for column in blotter.extra_columns))
    if missing := [name for name in needed if dataset.column(name) is None]:
        yield f"blotter: {dataset.name} has no columns {missing}"
        return
    if (trades := samples.get(blotter.dataset)) is not None and trades.num_rows:
        if wrong := _values(trades, "side") - set(blotter.allowed_sides):
            yield f"blotter: the model proposed {sorted(map(str, wrong))}, which it does not allow"
        faces = trades.column("face_usd").to_pylist()
        if odd := [face for face in faces if round(face) % blotter.lot_increment_usd]:
            yield f"blotter: {len(odd)} proposals are not whole lots of {blotter.lot_increment_usd}, such as {odd[0]}"
        if small := [face for face in faces if face < blotter.min_trade_usd]:
            yield f"blotter: {len(small)} proposals are under the least trade of {blotter.min_trade_usd}, such as {small[0]}"
    if (checks := samples.get("compliance")) is not None and (unknown := [badge.rule_id for badge in blotter.compliance_badges if badge.rule_id not in _values(checks, "rule_id")]):
        yield f"blotter: no rule check is named {unknown}"
