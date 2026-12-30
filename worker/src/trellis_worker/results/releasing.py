"""A release check: a candidate version of a model solves saved runs again, and each portfolio's result is held against
what the live version saved. The comparison is the one `trellis diff` and `trellis regress` make: the same tables, keys
and tolerances. The checks are data the model ships in `release_checks.json`; nothing here names a model."""

import json
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Annotated, Literal, Self

import pandas as pd
import trellis
from fi_core.diff import diff_frames
from fi_core.storage import Root
from fi_core.views import ValueFormat
from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, TypeAdapter, model_validator
from trellis import research
from trellis.contract import PORTFOLIO_ID
from trellis.runs import align_columns
from trellis.snapshots import Saved, read_results

from trellis_worker.registry import RegisteredModel
from trellis_worker.results import rollups
from trellis_worker.results.schemas import ParamDiff, PortfolioStatus

POLICY_FILE = "release_checks.json"
JSON: TypeAdapter[JsonValue] = TypeAdapter(JsonValue)
SHOWN_ROWS = 200
"""The rows of each table a difference holds. It counts them all."""

type CheckStatus = Literal["pass", "fail", "person"]
type Text = Annotated[str, StringConstraints(min_length=1, max_length=400)]
type Slug = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]


class Part(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Tolerance(Part):
    """Two numbers are the same within `absolute + relative * the larger one's size`. Text and whole numbers match exactly."""

    absolute: Annotated[float, Field(ge=0)] = 0.0
    relative: Annotated[float, Field(ge=0, lt=1)] = 0.0


class Rule(Part):
    """One check. A `question` is a person's to answer. Any other kind measures a number and holds it to `at_most`; over
    that it fails, or with `over: person` asks someone to decide."""

    id: Slug
    label: Text
    help: Annotated[str, StringConstraints(max_length=600)] = ""
    kind: Literal["faults", "newly_rejected", "changed_share", "metric_change", "question"]
    at_most: Annotated[float, Field(ge=0)] | None = None
    over: Literal["fail", "person"] = "fail"
    metric: str | None = None
    """For `metric_change`: how far this metric moved, at most, on any portfolio both versions accepted."""
    format: ValueFormat | None = None

    @model_validator(mode="after")
    def _has_what_its_kind_needs(self) -> Self:
        if (self.kind == "question") != (self.at_most is None):
            msg = f"check {self.id}: every kind but a question needs at_most, and a question takes none"
            raise ValueError(msg)
        if (self.kind == "metric_change") != (self.metric is not None):
            msg = f"check {self.id}: metric goes with metric_change, which needs one"
            raise ValueError(msg)
        return self


class Policy(Part):
    """What a model's release is held to."""

    saved_runs: Annotated[int, Field(ge=1, le=30)] = 5
    """How many saved runs a check starts with. The person who starts it may choose others."""
    tolerance: Tolerance = Tolerance()
    checks: Annotated[tuple[Rule, ...], Field(min_length=1, max_length=40)]

    @model_validator(mode="after")
    def _names_each_check_once(self) -> Self:
        ids = [rule.id for rule in self.checks]
        if len(set(ids)) != len(ids):
            msg = "each check needs an id of its own"
            raise ValueError(msg)
        return self


def policy_of(model: RegisteredModel) -> Policy | None:
    """What the model declares beside its `model.py`, or None. A metric it names must be one the model reports."""
    file = model.trellis.directory / POLICY_FILE
    if not file.is_file():
        return None
    policy = Policy.model_validate_json(file.read_text(encoding="utf-8"))
    declared = model.trellis.metrics
    known = set() if declared is None else set(declared.model_fields)
    if unknown := sorted({rule.metric for rule in policy.checks if rule.metric is not None} - known):
        msg = f"{model.model_id}'s {POLICY_FILE} names metrics it does not report: {unknown}"
        raise ValueError(msg)
    return policy


# what a comparison finds


class Outcome(BaseModel):
    status: PortfolioStatus | None
    """None where that version did not solve the portfolio."""
    reasons: list[str]


class MetricPair(BaseModel):
    name: str
    label: str
    format: ValueFormat | None
    before: float | None
    after: float | None
    changed: bool
    """Beyond the tolerance."""


class Cell(BaseModel):
    column: str
    before: JsonValue
    after: JsonValue


class RowChange(BaseModel):
    change: Literal["added", "removed", "changed"]
    key: str
    cells: list[Cell]


class TableChange(BaseModel):
    table: str
    row_count: int
    """The rows that differ, of which `rows` holds the first."""
    rows: list[RowChange]


class Difference(BaseModel):
    """One portfolio of one saved run, before and after."""

    portfolio_id: str
    before: Outcome
    after: Outcome
    metrics: list[MetricPair]
    tables: list[TableChange]

    @property
    def is_failure(self) -> bool:
        return self.after.status in ("fault", None)


def compare(model: RegisteredModel, before: Path, after: Path, tolerance: Tolerance, *, portfolios: Sequence[str] | None = None) -> dict[str, Difference]:
    """Each portfolio of the two snapshots whose results differ, or with `portfolios`, those, differing or not."""
    was, now = (read_results(Root.at(str(folder))) for folder in (before, after))
    before_ends, after_ends = _ends(was), _ends(now)
    chosen = list(portfolios) if portfolios is not None else list(dict.fromkeys([*before_ends, *after_ends]))
    rows: dict[str, dict[str, list[RowChange]]] = defaultdict(lambda: defaultdict(list))
    for name, (old, new, key) in _tables(before, after, was, now, tolerance).items():
        if portfolios is not None and PORTFOLIO_ID in old:
            old, new = (frame[frame[PORTFOLIO_ID].astype(str).isin(chosen)] for frame in (old, new))  # noqa: PLW2901 -- narrowed to what was asked
        for portfolio, row in _changes(old, new, key, tolerance):
            rows[portfolio][name].append(row)
    if was.group_metrics is not None or now.group_metrics is not None:
        _group_changes(after, was, now, tolerance, rows)
    before_metrics, after_metrics = _metrics(was), _metrics(now)
    found = {}
    for portfolio in chosen:
        ends = before_ends.get(portfolio, _nothing()), after_ends.get(portfolio, _nothing())
        metrics = _paired(model, before_metrics.get(portfolio, {}), after_metrics.get(portfolio, {}), tolerance)
        tables = [TableChange(table=name, row_count=len(held), rows=held[:SHOWN_ROWS]) for name, held in rows.get(portfolio, {}).items()]
        same = ends[0] == ends[1] and not tables and not any(metric.changed for metric in metrics)
        if portfolios is not None or not same:
            found[portfolio] = Difference(portfolio_id=portfolio, before=ends[0], after=ends[1], metrics=metrics, tables=tables)
    return found


def _nothing() -> Outcome:
    return Outcome(status=None, reasons=[])


def _ends(saved: Saved) -> dict[str, Outcome]:
    """How each portfolio ended. Its reasons are in one order, so that only what they say is compared."""
    why: dict[str, list[str]] = defaultdict(list)
    for portfolio, reason in zip(saved.reasons[PORTFOLIO_ID].astype(str), saved.reasons["reason"].astype(str), strict=True):
        why[portfolio].append(reason)
    found = {}
    for portfolio, status in zip(saved.portfolios[PORTFOLIO_ID].astype(str), saved.portfolios["status"].astype(str), strict=True):
        reasons = sorted(why.get(portfolio, []))
        ended: PortfolioStatus = "accepted" if status == "accepted" else "fault" if rollups.is_fault(reasons) else "rejected"
        found[portfolio] = Outcome(status=ended, reasons=reasons)
    return found


type Compared = dict[str, tuple[pd.DataFrame, pd.DataFrame, tuple[str, ...]]]


def _tables(before: Path, after: Path, was: Saved, now: Saved, tolerance: Tolerance) -> Compared:
    """Every result table either version saved, in the older one's order, with the key its rows are matched by."""
    roots = [Root.at(str(folder)) for folder in (after, before)]
    previous, current = was.tables.tables, now.tables.tables
    found: Compared = {}
    for name in dict.fromkeys([*sorted(previous, key=lambda one: one != "proposals"), *sorted(current)]):
        if (pair := research.pair_frames(previous.get(name), current.get(name))) is None:
            continue
        key = next((held for root in roots if (held := research.saved_table_key(root, name)) is not None and held), ())
        usable = research.comparable_key(name, key, *pair, atol=tolerance.absolute, rtol=tolerance.relative)
        old, new = align_columns(*pair)
        found[name] = old, new, usable
    return found


def _changes(old: pd.DataFrame, new: pd.DataFrame, key: tuple[str, ...], tolerance: Tolerance) -> list[tuple[str, RowChange]]:
    """Each row that differs, with the portfolio it belongs to."""
    diff = diff_frames(old, new, key=key, atol=tolerance.absolute, rtol=tolerance.relative) if key else diff_frames(old, new, key=())
    whole: list[tuple[str, RowChange]] = []
    by_key: dict[str, tuple[str, RowChange]] = {}
    for row in diff.diffs.to_dict("records"):
        kind = str(row["kind"])
        before, after = (_read(row[side]) for side in ("before", "after"))
        named = _read(row["key"])
        parts = dict(named) if isinstance(named, dict) else {}
        if kind == "changed":
            text = str(row["key"])
            if text not in by_key:
                by_key[text] = _portfolio(parts), RowChange(change="changed", key=_key_text(parts), cells=[])
                whole.append(by_key[text])
            by_key[text][1].cells.append(Cell(column=str(row["column"]), before=before, after=after))
            continue
        held = after if kind == "added" else before
        values = dict(held) if isinstance(held, dict) else {}
        portfolio = _portfolio(parts or values)
        cells = [
            Cell(column=column, before=None if kind == "added" else value, after=value if kind == "added" else None)
            for column, value in values.items()
            if value is not None and column != PORTFOLIO_ID
        ]
        whole.append((portfolio, RowChange(change="added" if kind == "added" else "removed", key=_key_text(parts), cells=cells)))
    return whole


def _read(value: object) -> JsonValue:
    """A value `diff_frames` wrote. JSON has no infinity, so one reads as nothing."""
    if value is None or value is pd.NA or value != value:  # noqa: PLR0124 -- only NaN differs from itself
        return None
    return JSON.validate_python(json.loads(str(value), parse_constant=lambda _: None))


def _portfolio(parts: Mapping[str, JsonValue]) -> str:
    return str(parts.get(PORTFOLIO_ID, ""))


def _key_text(parts: Mapping[str, JsonValue]) -> str:
    return ", ".join(str(value) for name, value in parts.items() if name != PORTFOLIO_ID)


def _group_changes(after: Path, was: Saved, now: Saved, tolerance: Tolerance, rows: dict[str, dict[str, list[RowChange]]]) -> None:
    """A group's metrics belong to every portfolio decided in it."""
    pair = research.pair_frames(was.group_metrics, now.group_metrics)
    plan = trellis.open_run(after, env_file=None).info.plan
    if pair is None or plan is None:
        return
    members = {step.id: step.portfolios() for step in plan.leaves() if step.kind == "group"}
    diff = diff_frames(*pair, key=("group_id", "metric"), atol=tolerance.absolute, rtol=tolerance.relative)
    for row in diff.diffs.to_dict("records"):
        key = _read(row["key"])
        group, metric = (str(key["group_id"]), str(key["metric"])) if isinstance(key, dict) else ("", "")
        sides = [held["value"] if isinstance(held := _read(row[side]), dict) else held for side in ("before", "after")]
        kind: Literal["added", "removed", "changed"] = "added" if row["kind"] == "added" else "removed" if row["kind"] == "removed" else "changed"
        for portfolio in members.get(group, []):
            rows[portfolio]["group_metrics"].append(RowChange(change=kind, key=group, cells=[Cell(column=metric, before=sides[0], after=sides[1])]))


def _metrics(saved: Saved) -> dict[str, dict[str, float | None]]:
    found: dict[str, dict[str, float | None]] = defaultdict(dict)
    for portfolio, metric, value in zip(saved.metrics[PORTFOLIO_ID].astype(str), saved.metrics["metric"].astype(str), saved.metrics["value"], strict=True):
        found[portfolio][metric] = rollups.finite(value)
    return found


def _paired(model: RegisteredModel, before: Mapping[str, float | None], after: Mapping[str, float | None], tolerance: Tolerance) -> list[MetricPair]:
    """The model's headline metrics first, in its views' order and words, then the rest."""
    shown = {kpi.key: (kpi.label, kpi.format) for kpi in model.spec.kpis if kpi.source == "metrics"}
    names = [name for name in dict.fromkeys([*shown, *before, *after]) if name in before or name in after]
    if not names:
        return []
    frames = [pd.DataFrame({"metric": pd.Series(list(side), dtype="str"), "value": pd.Series(list(side.values()), dtype="float64")}) for side in (before, after)]
    diff = diff_frames(*frames, key=("metric",), atol=tolerance.absolute, rtol=tolerance.relative)
    changed = {str(key["metric"]) for text in diff.diffs["key"] if isinstance(key := json.loads(text), dict)}
    return [
        MetricPair(
            name=name,
            label=shown[name][0] if name in shown else name.replace("_", " ").capitalize(),
            format=shown[name][1] if name in shown else None,
            before=before.get(name),
            after=after.get(name),
            changed=name in changed,
        )
        for name in names
    ]


# what the comparison comes to


class Day(BaseModel):
    """One saved run the candidate solved again."""

    run_id: int
    as_of_date: str
    portfolio_count: int
    matched_count: int
    error: str | None = None
    """Why the candidate could not solve it at all."""


class Item(BaseModel):
    """A portfolio of a saved run that did not match, as a list shows it."""

    run_id: int
    portfolio_id: str
    outcome: Literal["changed", "failed"]
    before_status: PortfolioStatus | None
    after_status: PortfolioStatus | None
    headline: str


class CheckResult(BaseModel):
    id: str
    status: CheckStatus
    measured: float | None
    detail: str


class Report(BaseModel):
    """What the runner reads. It decides the verdict itself, from these and from what people answered."""

    days: list[Day]
    items: list[Item]
    checks: list[CheckResult]


class Trial(BaseModel):
    """One portfolio of a saved run, solved alone on the candidate with other params."""

    param_diffs: list[ParamDiff]
    difference: Difference


def headline(difference: Difference) -> str:
    """The most telling thing about a difference, in a line."""
    before, after = difference.before, difference.after
    if before.status != after.status:
        return after.reasons[0] if after.reasons else f"{before.status or 'absent'} before, {after.status or 'absent'} now"
    changed = [metric.label for metric in difference.metrics if metric.changed]
    trades = sum(table.row_count for table in difference.tables if table.table == "proposals")
    parts = [f"{trades} {'trade' if trades == 1 else 'trades'} changed"] if trades else []
    if changed:
        parts.append(f"{', '.join(changed[:3])}{f' and {len(changed) - 3} more' if len(changed) > 3 else ''} moved")
    return "; ".join(parts) or "Only supporting tables or reasons changed"


def item(run_id: int, difference: Difference) -> Item:
    return Item(
        run_id=run_id,
        portfolio_id=difference.portfolio_id,
        outcome="failed" if difference.is_failure else "changed",
        before_status=difference.before.status,
        after_status=difference.after.status,
        headline=headline(difference),
    )


def evaluate(policy: Policy, days: Sequence[Day], found: Sequence[tuple[Item, Difference | None]], *, moves: Mapping[str, float] | None = None) -> list[CheckResult]:
    """Every check of the policy, in its order. `moves` is the largest change of each metric, on portfolios both accept."""
    total = sum(day.portfolio_count for day in days)
    items = [item for item, _ in found]
    measures = {
        "faults": float(sum(item.outcome == "failed" for item in items)),
        "newly_rejected": float(sum(item.before_status == "accepted" and item.after_status == "rejected" for item in items)),
        "changed_share": len(items) / total if total else 0.0,
    }
    results = []
    for rule in policy.checks:
        if rule.kind == "question" or rule.at_most is None:
            results.append(CheckResult(id=rule.id, status="person", measured=None, detail=""))
            continue
        value = (moves or {}).get(str(rule.metric), 0.0) if rule.kind == "metric_change" else measures[rule.kind]
        status: CheckStatus = "pass" if value <= rule.at_most else rule.over
        results.append(CheckResult(id=rule.id, status=status, measured=value, detail=_detail(rule, value, total)))
    return results


def _detail(rule: Rule, value: float, total: int) -> str:
    limit = rule.at_most or 0.0
    match rule.kind:
        case "changed_share":
            return f"{value * total:.0f} of {total} results differ ({value:.0%}). The limit is {limit:.0%}."
        case "metric_change":
            return f"The largest move is {_figure(value, rule.format)}. The limit is {_figure(limit, rule.format)}."
        case _:
            return f"{value:.0f} of {total}. The limit is {limit:.0f}."


def _figure(value: float, style: ValueFormat | None) -> str:
    if style is None:
        return f"{value:,.6g}"
    match style.kind:
        case "bps":
            return f"{value * 1e4:,.{style.decimals}f} bp"
        case "percent":
            return f"{value * 1e2:,.{style.decimals}f}%"
        case "currency":
            return f"${value:,.{style.decimals}f}"
        case _:
            return f"{value:,.{style.decimals}f}"


def largest_moves(policy: Policy, differences: Sequence[Difference]) -> dict[str, float]:
    """How far each metric the policy limits moved, on portfolios both versions accepted."""
    limited = {rule.metric for rule in policy.checks if rule.metric is not None}
    moves: dict[str, float] = {}
    for difference in differences:
        if difference.before.status != "accepted" or difference.after.status != "accepted":
            continue
        for metric in difference.metrics:
            if metric.name in limited and metric.before is not None and metric.after is not None:
                moves[metric.name] = max(moves.get(metric.name, 0.0), abs(metric.after - metric.before))
    return moves
