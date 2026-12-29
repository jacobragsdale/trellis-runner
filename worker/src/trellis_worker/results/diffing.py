"""Two runs of a model side by side: what was asked differently, and what came of it, from the headline numbers down to each
trade. The model's spec says what to compare: its `diff` names the metrics, the breakdown and what makes two trades one."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import numpy as np
import pandas as pd
import pyarrow as pa
import trellis
from fi_core.views import MetricAxis
from fi_core.views.layout import ListedOrder
from pydantic import JsonValue

from trellis_worker.registry import RegisteredModel
from trellis_worker.results import rollups
from trellis_worker.results.arrow_ipc import read_arrow, write_arrow
from trellis_worker.results.blotter import plain_text
from trellis_worker.results.rollups import finite, plain
from trellis_worker.results.schemas import (
    BreakdownDiff,
    ChangeType,
    KpiDiff,
    ParamDiff,
    PlainValue,
    PortfolioChange,
    PortfolioStatus,
    PortfolioTransitions,
    RunDiff,
    RunSummary,
    TradeDiff,
    TradeDiffPage,
    TradeDiffSummary,
)

BOTH = ("base", "compare")
SAME = 1e-9
"""How far apart two numbers may be, as a part of them, and still be the same: a solver's last digits are noise."""
COMPARED = ("face_usd", "limit_price", "net_money_usd")
"""What every model's trades have, compared whether or not the spec lists it."""
ORDER: tuple[ChangeType, ...] = ("modified", "added", "removed", "unchanged")


@dataclass(frozen=True)
class Side:
    """One of the two runs."""

    summary: RunSummary
    root: Path
    snapshot_id: str


@dataclass(frozen=True)
class Trades:
    """Every trade of either run, matched by the spec's key: a row each, `base_` and `compare_` columns beside each other."""

    rows: pd.DataFrame
    key: tuple[str, ...]
    columns: tuple[str, ...]
    changed: dict[str, np.ndarray]
    """By column, whether it differs on each row."""


def compare_runs(model: RegisteredModel, base: Side, compare: Side, output: Path) -> RunDiff:
    """Read the saved trade and breakdown tables instead of rebuilding every view."""
    spec = model.spec.diff
    sides = (base, compare)
    runs = [trellis.open_run(side.root / "snapshots" / side.snapshot_id, env_file=None) for side in sides]
    metrics = [rollups.accepted_metrics(model, run) for run in runs]
    trade_tables = [read_arrow(side.root / "analysis" / spec.trade_dataset) for side in sides]
    breakdown_tables = [read_arrow(side.root / "analysis" / spec.breakdown_dataset) for side in sides]
    trades = _trades([plain_text(table.to_pandas()) for table in trade_tables], spec.trade_key, spec.trade_diff_columns)
    breakdown = _breakdown(model, [plain_text(table.to_pandas()) for table in breakdown_tables])
    output.mkdir()
    write_arrow(trades_table(trades, trade_tables[1].schema), output / "trades")
    write_arrow(breakdown_table(breakdown, breakdown_tables[1].schema.field(spec.metric_column), spec.dimension_column), output / "breakdown")
    count = len(trades.rows)
    return RunDiff(
        base_run=base.summary,
        compare_run=compare.summary,
        param_diffs=param_diffs(model, base.summary.params, compare.summary.params),
        kpi_diffs=[_kpi_diff(axis, *(rollups.along(values, axis) for values in metrics)) for axis in spec.headline_metrics],
        portfolio_transitions=_transitions(*(_standing(run.portfolios, run.reasons) for run in runs)),
        breakdown_diffs=breakdown,
        trade_diff_summary=_trade_summary(trades.rows),
        trade_diffs=TradeDiffPage(items=[_trade(trades, i) for i in range(count)], total_count=count, filtered_count=count, limit=count, offset=0),
    )


def _breakdown(model: RegisteredModel, frames: Sequence[pd.DataFrame]) -> list[BreakdownDiff]:
    spec = model.spec.diff
    base, compare = (_grouped(frame, spec.dimension_column, spec.metric_column, spec.metric_rollup) for frame in frames)
    ordered = (spec.before_after_layout.orders or {}).get(spec.dimension_column)
    listed = list(ordered.values) if isinstance(ordered, ListedOrder) else []
    empty = 0.0 if spec.metric_rollup == "sum" else None  # nothing held of a sector is zero dollars, but no average
    found = []
    for dimension in sorted({*base, *compare}, key=lambda one: _place(one, listed)):
        before, after = base.get(dimension, empty), compare.get(dimension, empty)
        found.append(BreakdownDiff(dimension=dimension, base_value=before, compare_value=after, delta=_less(after, before)))
    return found


# the parts


def param_diffs(model: RegisteredModel, base: Mapping[str, JsonValue], compare: Mapping[str, JsonValue]) -> list[ParamDiff]:
    """Each param that differs, in the order of the model's form."""
    return [
        ParamDiff(name=name, label=field.label, format=field.format, base=before, compare=after)
        for name, field in model.spec.param_fields().items()
        if (before := rollups.at_path(base, name)) != (after := rollups.at_path(compare, name))
    ]


def _less(after: float | None, before: float | None) -> float | None:
    return None if after is None or before is None else after - before


def _kpi_diff(axis: MetricAxis, before: float | None, after: float | None) -> KpiDiff:
    delta = _less(after, before)
    return KpiDiff(
        metric=axis.metric,
        label=axis.label,
        format=axis.format,
        good=axis.good,
        base=before,
        compare=after,
        delta=delta,
        delta_pct=None if delta is None or before is None or before == 0 else delta / abs(before),
    )


def _standing(portfolios: pd.DataFrame, reasons: pd.DataFrame) -> dict[str, tuple[PortfolioStatus, str | None]]:
    """How each portfolio of a run ended, and the reasons it was given."""
    why = reasons.assign(reason=reasons["reason"].astype(str)).groupby(reasons["portfolio_id"].astype(str))["reason"].agg("; ".join).to_dict()
    found: dict[str, tuple[PortfolioStatus, str | None]] = {}
    for portfolio, status in zip(portfolios["portfolio_id"].astype(str), portfolios["status"].astype(str), strict=True):
        reason = None if (given := why.get(portfolio)) is None else str(given)
        found[portfolio] = ("accepted", None) if status == "accepted" else ("fault" if rollups.is_fault(reason or "") else "rejected", reason)
    return found


def _transitions(base: dict[str, tuple[PortfolioStatus, str | None]], compare: dict[str, tuple[PortfolioStatus, str | None]]) -> PortfolioTransitions:
    moves = Counter((base[portfolio][0] == "accepted", compare[portfolio][0] == "accepted") for portfolio in base.keys() & compare.keys())
    nothing: tuple[None, None] = (None, None)
    changed = []
    for portfolio in dict.fromkeys([*base, *compare]):
        (before, why_before), (after, why_after) = base.get(portfolio, nothing), compare.get(portfolio, nothing)
        if before != after:
            changed.append(PortfolioChange(portfolio_id=portfolio, base_status=before, compare_status=after, reason=why_after or why_before))
    return PortfolioTransitions(
        stayed_accepted=moves[True, True],
        newly_accepted=moves[False, True],
        newly_rejected=moves[True, False],
        stayed_rejected=moves[False, False],
        only_in_base=len(base.keys() - compare.keys()),
        only_in_compare=len(compare.keys() - base.keys()),
        changed_portfolios=changed,
    )


def _grouped(frame: pd.DataFrame, dimension: str, metric: str, rollup: str) -> dict[PlainValue, float | None]:
    if frame.empty:
        return {}
    return {plain(key): finite(value) for key, value in frame.groupby(dimension, observed=True, dropna=False)[metric].agg(rollup).items()}


def _place(dimension: PlainValue, listed: Sequence[str]) -> tuple[int, float, str]:
    """Where a group goes: in the layout's order, then numbers by size, then text, and nothing last."""
    if str(dimension) in listed:
        return 0, float(listed.index(str(dimension))), ""
    if isinstance(dimension, int | float):
        return 1, float(dimension), ""
    return (3, 0.0, "") if dimension is None else (2, 0.0, dimension)


# trades


def _trades(frames: Sequence[pd.DataFrame], key: tuple[str, ...], also: tuple[str, ...]) -> Trades:
    """The two runs' trades side by side. A key a run repeats is matched in order, so no trade is counted twice."""
    columns = tuple(dict.fromkeys([*(name for name in COMPARED if name not in key), *(name for name in also if name not in key)]))
    join = [*key, "__nth"]
    before, after = (
        frame[[*key, *columns]].assign(__nth=frame.groupby(list(key), observed=True, dropna=False).cumcount()).rename(columns={name: f"{side}_{name}" for name in columns})
        for side, frame in zip(BOTH, frames, strict=True)
    )
    rows = before.merge(after, on=join, how="outer", indicator="__in", sort=False).drop(columns="__nth")
    found_in = rows.pop("__in").astype(str)
    in_both = (found_in == "both").to_numpy()
    changed = {name: in_both & ~_same(rows[f"base_{name}"], rows[f"compare_{name}"]) for name in columns}
    modified = np.logical_or.reduce(list(changed.values()))
    kinds = np.select([(found_in == "right_only").to_numpy(), (found_in == "left_only").to_numpy(), modified], ["added", "removed", "modified"], "unchanged")
    face = [rows[f"{side}_face_usd"].astype("float64").fillna(0.0) for side in BOTH]
    rows = rows.assign(change_type=kinds, delta_face_usd=face[1] - face[0])
    place = pd.Series(kinds).map({kind: number for number, kind in enumerate(ORDER)}).to_numpy()
    order = np.lexsort((-rows["delta_face_usd"].abs().to_numpy(), place))  # changes first, and the largest of each first
    return Trades(rows.iloc[order].reset_index(drop=True), key, columns, {name: flags[order] for name, flags in changed.items()})


def _same(before: pd.Series, after: pd.Series) -> np.ndarray:
    if pd.api.types.is_numeric_dtype(before) and pd.api.types.is_numeric_dtype(after):
        return np.isclose(before.to_numpy(dtype="float64", na_value=np.nan), after.to_numpy(dtype="float64", na_value=np.nan), rtol=SAME, atol=SAME, equal_nan=True)
    return ((before == after) | (before.isna() & after.isna())).to_numpy(dtype=bool)


def _trade_summary(rows: pd.DataFrame) -> TradeDiffSummary:
    counts = Counter(rows["change_type"])
    base, compare = (float(rows[f"{side}_face_usd"].astype("float64").sum()) for side in BOTH)
    return TradeDiffSummary(
        added_count=counts["added"],
        removed_count=counts["removed"],
        modified_count=counts["modified"],
        unchanged_count=counts["unchanged"],
        base_gross_usd=base,
        compare_gross_usd=compare,
        delta_gross_usd=compare - base,
    )


def _trade(trades: Trades, place: int) -> TradeDiff:
    row = trades.rows.iloc[place]
    kind = cast("ChangeType", row["change_type"])
    sides: list[dict[str, PlainValue] | None] = [
        None if kind == missing else {name: plain(row[f"{side}_{name}"]) for name in trades.columns} for side, missing in zip(BOTH, ("added", "removed"), strict=True)
    ]
    return TradeDiff(
        change_type=kind,
        key={name: plain(row[name]) for name in trades.key},
        base=sides[0],
        compare=sides[1],
        changed_columns=[name for name in trades.columns if trades.changed[name][place]],
        delta_face_usd=float(row["delta_face_usd"]),
    )


# as Arrow


def breakdown_table(rows: list[BreakdownDiff], source: pa.Field, dimension: str) -> pa.Table:
    """The breakdown as a chart reads it: the dimension by its own name, then `base_value`, `compare_value` and `delta`, in the
    metric's own format."""
    values = {"base_value": [row.base_value for row in rows], "compare_value": [row.compare_value for row in rows], "delta": [row.delta for row in rows]}
    names = pa.array([None if row.dimension is None else str(row.dimension) for row in rows], type=pa.string())
    fields = [pa.field(dimension, pa.string()), *(pa.field(name, pa.float64(), metadata=source.metadata) for name in values)]
    return pa.Table.from_arrays([names, *(pa.array(column, type=pa.float64()) for column in values.values())], schema=pa.schema(fields))


def trades_table(trades: Trades, source: pa.Schema) -> pa.Table:
    """Every trade of either run, flat: `change_type`, the key, `base_` and `compare_` beside each other for each number, and
    `delta_face_usd`, with each number in its own format. Text says what a trade is, so it has one column under its own name,
    dictionary-encoded: `A → B` where the runs differ."""
    texts = {name: _either(trades, name) for name in trades.columns if is_text(source.field(name).type)}
    fields = [pa.field("change_type", pa.dictionary(pa.int32(), pa.string())), *(source.field(name) for name in trades.key)]
    fields += [source.field(name).with_nullable(True) for name in texts]
    fields += [source.field(name).with_name(f"{side}_{name}").with_nullable(True) for name in trades.columns if name not in texts for side in BOTH]
    fields.append(source.field("face_usd").with_name("delta_face_usd"))
    return pa.Table.from_arrays([_column(texts.get(field.name, trades.rows.get(field.name)), field.type) for field in fields], schema=pa.schema(fields))


def is_text(kind: pa.DataType) -> bool:
    return bool(pa.types.is_string(kind.value_type if pa.types.is_dictionary(kind) else kind))


def _either(trades: Trades, name: str) -> pd.Series:
    """What either run says of each trade, and both where they say different things of it."""
    before, after = trades.rows[f"base_{name}"], trades.rows[f"compare_{name}"]
    return after.where(after.notna(), before).where(~trades.changed[name], before.astype(str) + " → " + after.astype(str))


def _column(values: pd.Series, kind: pa.DataType) -> pa.Array:
    if pa.types.is_dictionary(kind):
        return pa.array(values, type=pa.string(), from_pandas=True).dictionary_encode().cast(kind)
    if pa.types.is_integer(kind) or pa.types.is_boolean(kind):  # an outer join leaves gaps, which pandas holds as floats or objects
        return pa.array([plain(value) for value in values], type=pa.float64() if pa.types.is_integer(kind) else kind).cast(kind)
    return pa.array(values, type=kind, from_pandas=True)
