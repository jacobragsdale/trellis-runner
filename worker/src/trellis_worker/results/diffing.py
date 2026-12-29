"""Two runs of a model side by side: what was asked differently, and what came of it, from the headline numbers down to each
trade. The model's spec says what to compare: its `diff` names the metrics, the breakdown and what makes two trades one."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, cast

import numpy as np
import pandas as pd
import pyarrow as pa
from fi_core.views import MetricAxis
from fi_core.views.layout import ListedOrder
from pydantic import JsonValue

from trellis_worker.registry import StudioModel
from trellis_worker.results import problems, rollups
from trellis_worker.results.arrow_ipc import arrow_bytes
from trellis_worker.results.blotter import plain_text
from trellis_worker.results.cache import Cache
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
from trellis_worker.results.snapshots import MEGABYTE, Snapshots

type DiffKind = Literal["breakdown", "trades"]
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
    snapshot_id: str


@dataclass(frozen=True)
class Trades:
    """Every trade of either run, matched by the spec's key: a row each, `base_` and `compare_` columns beside each other."""

    rows: pd.DataFrame
    key: tuple[str, ...]
    columns: tuple[str, ...]
    changed: dict[str, np.ndarray]
    """By column, whether it differs on each row."""


@dataclass(frozen=True)
class Compared:
    """What two finished runs differ by, which never changes."""

    kpis: list[KpiDiff]
    portfolios: PortfolioTransitions
    breakdown: list[BreakdownDiff]
    trades: Trades
    trade_summary: TradeDiffSummary


class Diffs:
    """The comparisons in use."""

    def __init__(self, snapshots: Snapshots) -> None:
        self._snapshots = snapshots
        self._found: Cache[tuple[str, str], Compared] = Cache(16)
        self._streams: Cache[tuple[str, str, DiffKind], bytes] = Cache(32, most_bytes=64 * MEGABYTE, size=len)

    def between(self, model: StudioModel, base: Side, compare: Side) -> Compared:
        return self._found.get((base.snapshot_id, compare.snapshot_id), lambda: self._compare(model, (base, compare)))

    def stream(self, model: StudioModel, base: Side, compare: Side, kind: DiffKind) -> bytes:
        """The breakdown or the trades as an Arrow IPC stream."""

        def make() -> bytes:
            spec, found = model.spec.diff, self.between(model, base, compare)
            tables = self._snapshots.tables(model, compare.snapshot_id)
            if kind == "breakdown":
                return arrow_bytes(breakdown_table(found, tables[spec.breakdown_dataset].schema.field(spec.metric_column), spec.dimension_column))
            return arrow_bytes(trades_table(found, tables[spec.trade_dataset].schema))

        return self._streams.get((base.snapshot_id, compare.snapshot_id, kind), make)

    def _compare(self, model: StudioModel, sides: tuple[Side, Side]) -> Compared:
        spec = model.spec.diff
        runs = [self._snapshots.open(side.snapshot_id) for side in sides]
        tables = [self._snapshots.tables(model, side.snapshot_id) for side in sides]
        metrics = [rollups.accepted_metrics(model, run) for run in runs]
        trades = _trades([plain_text(found[spec.trade_dataset].to_pandas()) for found in tables], spec.trade_key, spec.trade_diff_columns)
        return Compared(
            kpis=[_kpi_diff(axis, *(rollups.along(found, axis) for found in metrics)) for axis in spec.headline_metrics],
            portfolios=_transitions(*(_standing(run.portfolios, run.reasons) for run in runs)),
            breakdown=self._breakdown(model, [plain_text(found[spec.breakdown_dataset].to_pandas()) for found in tables]),
            trades=trades,
            trade_summary=_trade_summary(trades.rows),
        )

    def _breakdown(self, model: StudioModel, frames: Sequence[pd.DataFrame]) -> list[BreakdownDiff]:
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


def param_diffs(model: StudioModel, base: Mapping[str, JsonValue], compare: Mapping[str, JsonValue]) -> list[ParamDiff]:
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


def trade_page(trades: Trades, *, change_type: str, search: str | None, limit: int, offset: int) -> TradeDiffPage:
    """A page of the trades of one kind, or `all`, or every one `changed`."""
    rows = trades.rows
    keep = (
        np.ones(len(rows), dtype=bool)
        if change_type == "all"
        else (rows["change_type"] != "unchanged").to_numpy()
        if change_type == "changed"
        else (rows["change_type"] == change_type).to_numpy()
    )
    if search is not None:
        text = search.casefold()
        found = np.zeros(len(rows), dtype=bool)
        for name in [name for name in rows.columns if rows[name].dtype == object and name != "change_type"]:
            found |= rows[name].fillna("").astype(str).str.casefold().str.contains(text, regex=False).to_numpy()
        keep &= found
    places = np.flatnonzero(keep)
    return TradeDiffPage(
        items=[_trade(trades, int(place)) for place in places[offset : offset + limit]], total_count=len(rows), filtered_count=len(places), limit=limit, offset=offset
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


def breakdown_table(compared: Compared, source: pa.Field, dimension: str) -> pa.Table:
    """The breakdown as a chart reads it: the dimension by its own name, then `base_value`, `compare_value` and `delta`, in the
    metric's own format."""
    rows = compared.breakdown
    values = {"base_value": [row.base_value for row in rows], "compare_value": [row.compare_value for row in rows], "delta": [row.delta for row in rows]}
    names = pa.array([None if row.dimension is None else str(row.dimension) for row in rows], type=pa.string())
    fields = [pa.field(dimension, pa.string()), *(pa.field(name, pa.float64(), metadata=source.metadata) for name in values)]
    return pa.Table.from_arrays([names, *(pa.array(column, type=pa.float64()) for column in values.values())], schema=pa.schema(fields))


def trades_table(compared: Compared, source: pa.Schema) -> pa.Table:
    """Every trade of either run, flat: `change_type`, the key, `base_` and `compare_` beside each other for each number, and
    `delta_face_usd`, with each number in its own format. Text says what a trade is, so it has one column under its own name,
    dictionary-encoded: `A → B` where the runs differ."""
    trades = compared.trades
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


def run_diff(model: StudioModel, base: Side, compare: Side, found: Compared, trades: TradeDiffPage) -> RunDiff:
    return RunDiff(
        base_run=base.summary,
        compare_run=compare.summary,
        param_diffs=param_diffs(model, base.summary.params, compare.summary.params),
        kpi_diffs=found.kpis,
        portfolio_transitions=found.portfolios,
        breakdown_diffs=found.breakdown,
        trade_diff_summary=found.trade_summary,
        trade_diffs=trades,
    )


def same_model(base: RunSummary, compare: RunSummary) -> str:
    """The model both are runs of. Runs of two models have nothing to compare."""
    if base.model_id != compare.model_id:
        raise problems.invalid(
            f"{base.code} is a run of {base.model_id} and {compare.code} of {compare.model_id}: compare two runs of one model.",
            [problems.FieldProblem(detail=f"{compare.code} is of {compare.model_id}.", parameter="compare_run_id")],
        )
    return base.model_id
