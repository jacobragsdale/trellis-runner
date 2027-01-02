"""Many portfolios as one number: a run's headline KPIs, its rules, why it turned portfolios down, and a sweep's frontier.
Pure arithmetic over frames, so a saved run, a sweep's variant and a comparison all count the same way."""

import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from itertools import starmap
from typing import cast

import numpy as np
import pandas as pd
import trellis
from fi_core.views import CompliancePanelSpec, KpiSpec, MetricAxis, ViewSpec
from fi_core.views.spec import ReferenceComparison, Rollup, RuleStatus
from pydantic import JsonValue

from trellis_worker.analysis import SLACK, wide_metrics
from trellis_worker.registry import RegisteredModel
from trellis_worker.results.schemas import KpiValue, PlainValue, PlanStep, RejectionReason, RuleSummary, RunPlan

NEAR = 0.05
"""How far from an `equal` reference still counts as meeting it, as a part of it."""
SHOWN_REASONS = 10
SHOWN_PORTFOLIOS = 5
_FAULT = re.compile(r"Error|, at \S+:\d+ in \w+")
_NUMBER = re.compile(r"-?\$?\d(?:[\d,]*\d)?(?:\.\d+)?%?")
_WORST: tuple[RuleStatus, ...] = ("fail", "warn", "pass")


def is_fault(reasons: str | Iterable[str]) -> bool:
    """Whether the model's code raised, rather than its rules deciding. Trellis rejects a portfolio either way, and words an
    exception as `KeyError: 'score', at models/income/model.py:84 in solve`; no rule's reason contains `Error`."""
    return bool(_FAULT.search(reasons)) if isinstance(reasons, str) else any(_FAULT.search(reason) for reason in reasons)


def finite(value: object) -> float | None:
    """A number JSON can hold, or None."""
    if not isinstance(value, int | float | np.integer | np.floating):
        return None
    return float(value) if math.isfinite(value) else None


def plain(value: object) -> PlainValue:
    """A cell of a frame as JSON writes it: nothing for a missing value, and a date in ISO form."""
    found = value.item() if isinstance(value, np.number | np.bool_) else value
    if isinstance(found, float):
        return finite(found)
    if found is None or isinstance(found, str | int):
        return found
    if found is pd.NaT or found is pd.NA:
        return None
    return found.isoformat() if isinstance(found, date) else str(found)


def plains(values: pd.Series) -> list[PlainValue]:
    """A column of a frame as JSON writes it: `plain` of each cell, which only text beside other types, a date or a number
    JSON cannot hold needs."""
    found = cast("list[PlainValue]", values.tolist())
    numbers = values.dtype.kind in "iub" or (values.dtype.kind == "f" and np.isfinite(values.to_numpy()).all())
    if numbers or set(map(type, found)) <= {str, type(None)}:
        return found
    return [plain(value) for value in found]


# metrics


def rolled(metrics: pd.DataFrame, metric: str, rollup: Rollup, weight: str | None) -> float | None:
    """One number for a column of `metrics`, which has a row per accepted portfolio; None where there is nothing to roll up,
    or a weighted mean has no weight."""
    if metric not in metrics.columns:
        return None
    values = metrics[metric].astype("float64")
    found = values.notna()
    if not found.any():
        return None
    match rollup:
        case "sum":
            result: object = values.sum()
        case "mean":
            result = values.mean()
        case "min":
            result = values.min()
        case "max":
            result = values.max()
        case "weighted_mean":
            weights = metrics[weight].astype("float64").where(found).fillna(0.0) if weight in metrics.columns else pd.Series(0.0, index=metrics.index)
            total = float(weights.sum())
            result = float((values.fillna(0.0) * weights).sum()) / total if total else None
    return finite(result)


def along(metrics: pd.DataFrame, axis: MetricAxis) -> float | None:
    return rolled(metrics, axis.metric, axis.rollup, axis.weight)


def accepted_metrics(model: RegisteredModel, run: trellis.OpenedRun) -> pd.DataFrame:
    """A row per accepted portfolio and a column per metric the model reports."""
    declared = model.trellis.metrics
    return pd.DataFrame() if declared is None else wide_metrics(run, declared)


def group_metrics(run: trellis.OpenedRun) -> pd.DataFrame:
    """A row per group solved together, and a column per metric; empty for a run that solved none so."""
    found = run.group_metrics
    if found is None or found.empty:
        return pd.DataFrame()
    return found.pivot_table(index="group_id", columns="metric", values="value", observed=True).reset_index()


def kpi_values(spec: ViewSpec, params: Mapping[str, JsonValue], metrics: pd.DataFrame, groups: pd.DataFrame) -> list[KpiValue]:
    """The spec's KPIs of one run, each against its reference."""
    return [_kpi(spec, kpi, params, groups if kpi.source == "group_metrics" else metrics) for kpi in spec.kpis]


def _kpi(spec: ViewSpec, kpi: KpiSpec, params: Mapping[str, JsonValue], metrics: pd.DataFrame) -> KpiValue:
    value, reference = rolled(metrics, kpi.key, kpi.rollup, kpi.weight), kpi.reference
    against: float | None = None
    if reference is not None:
        match reference.source:
            case "value":
                against = reference.value
            case "param":
                against = _param_limit(spec, kpi, str(reference.key), params)
            case "metric":
                against = rolled(metrics, str(reference.key), kpi.rollup, kpi.weight)
    return _stated(kpi, value, against)


def restated(spec: ViewSpec | None, recorded: Sequence[Mapping[str, JsonValue]]) -> list[KpiValue]:
    """A finished run's KPIs from its record, which holds their numbers. What each is called, how it reads and what it is held
    to are the spec's as it is now, so that runs solved before a spec was changed read as those solved since. One the spec no
    longer has, or of a model no longer here, reads as it did."""
    now = {} if spec is None else {kpi.key: kpi for kpi in spec.kpis}
    return [
        _stated(now[key], finite(held["value"]), finite(held["reference_value"]))
        if (key := str(held["key"])) in now
        else KpiValue.model_validate({"reference_delta": None, **held})
        for held in recorded
    ]


def _stated(kpi: KpiSpec, value: float | None, against: float | None) -> KpiValue:
    """The number and what it is read against, in the spec's words."""
    reference = kpi.reference
    return KpiValue(
        key=kpi.key,
        label=kpi.label,
        format=kpi.format,
        good=kpi.good,
        help=kpi.help,
        value=value,
        reference_label=None if reference is None else reference.label,
        reference_comparison=None if reference is None else reference.comparison,
        reference_value=against,
        reference_status=None if reference is None or value is None or against is None else _held(kpi, value, against, reference.comparison),
        reference_delta=None if reference is None or reference.comparison != "was" or value is None or against is None else value - against,
    )


def _param_limit(spec: ViewSpec, kpi: KpiSpec, name: str, params: Mapping[str, JsonValue]) -> float | None:
    """A param as a limit on `kpi`, in the KPI's unit. Metrics hold a spread as a fraction, while a param such as
    `min_spread_bps` counts basis points, which its own format says by not being one of a fraction."""
    limit = finite(at_path(params, name))
    field = spec.param_fields().get(name)
    counts = field is not None and field.format is not None and field.format.kind not in {"bps", "percent"}
    return limit / 1e4 if limit is not None and kpi.format.kind == "bps" and counts else limit


def _held(kpi: KpiSpec, value: float, against: float, comparison: ReferenceComparison) -> RuleStatus | None:
    """Whether a KPI keeps to its reference. A value best near zero is held by its size. What a number was is no limit, and one
    that is neither better high nor low has no verdict against a target."""
    room = SLACK * max(1.0, abs(against))
    size = abs(value) if kpi.good == "target_zero" else value
    match comparison:
        case "at_most":
            return "pass" if size <= against + room else "fail"
        case "at_least":
            return "pass" if size >= against - room else "fail"
        case "was":
            return None
        case _ if kpi.good == "neutral":
            return None
        case _:
            return "pass" if abs(value - against) <= max(room, NEAR * abs(against)) else "warn"


def at_path(params: Mapping[str, JsonValue], name: str) -> JsonValue:
    """The param at a dotted path, or None."""
    found: JsonValue = dict(params)
    for part in name.split("."):
        found = found.get(part) if isinstance(found, dict) else None
    return found


# rules and reasons


def compliance_panel(spec: ViewSpec) -> CompliancePanelSpec | None:
    """Where the model shows its rules, which says what its table and columns are called."""
    return next((panel for tab in spec.views for panel in tab.panels if isinstance(panel, CompliancePanelSpec)), None)


def rule_summaries(panel: CompliancePanelSpec, checks: pd.DataFrame) -> list[RuleSummary]:
    """Each rule of `checks`, in the order it first appears, with how many portfolios passed it."""
    ids = "rule_id" if "rule_id" in checks.columns else panel.rule_column
    found = []
    for rule_id, rows in checks.groupby(ids, sort=False, observed=True):
        counts = Counter(rows[panel.status_column].astype(str))
        first = rows.iloc[0]
        found.append(
            RuleSummary(
                rule_id=str(rule_id),
                rule=str(first[panel.rule_column]),
                category=str(first[panel.category_column]),
                unit=str(first[panel.unit_column]),
                detail=str(first[panel.detail_column]),
                worst_status=next(status for status in _WORST if counts[status]),
                pass_count=counts["pass"],
                warn_count=counts["warn"],
                fail_count=counts["fail"],
            )
        )
    return found


def rejection_reasons(reasons: pd.DataFrame) -> list[RejectionReason]:
    """Why portfolios were turned down, faults first and then the most common. A reason quotes the portfolio's own numbers,
    so those that differ only in them are one."""
    alike: dict[tuple[str, ...], list[tuple[str, str]]] = defaultdict(list)
    for portfolio, reason in zip(reasons["portfolio_id"].astype(str), reasons["reason"].astype(str), strict=True):
        alike[tuple(_NUMBER.split(reason))].append((portfolio, reason))
    found = list(starmap(_together, alike.items()))
    return sorted(found, key=lambda reason: (not reason.is_fault, -reason.count, reason.reason))[:SHOWN_REASONS]


def _together(words: tuple[str, ...], given: Sequence[tuple[str, str]]) -> RejectionReason:
    numbers = zip(*(_NUMBER.findall(reason) for _, reason in given), strict=True)
    shown = [seen[0] if len(set(seen)) == 1 else "…" for seen in numbers]
    portfolios = list(dict.fromkeys(portfolio for portfolio, _ in given))
    return RejectionReason(
        reason="".join(word + number for word, number in zip(words, [*shown, ""], strict=True)),
        example=given[0][1],
        count=len(portfolios),
        portfolio_ids=portfolios[:SHOWN_PORTFOLIOS],
        is_fault=is_fault(given[0][1]),
    )


# plans and sweeps


def run_plan(plan: trellis.Plan | None) -> RunPlan | None:
    """A plan as waves: what its outermost series solves one after another."""
    if plan is None:
        return None
    waves = plan.steps if plan.kind == "series" else (plan,)
    return RunPlan(
        waves=[[PlanStep(group_id=leaf.id if leaf.kind == "group" else None, portfolio_ids=leaf.portfolios()) for leaf in wave.leaves()] for wave in waves],
        tree=cast("JsonValue", plan.to_json()),
    )


def efficient(points: Sequence[tuple[float, float] | None], frontier: str) -> list[bool]:
    """Which points no other beats: as good on both axes, and better on one. `frontier` names the best corner, such as
    `min_x_max_y`. None, a variant that accepted nobody, is never one."""
    signs = (1.0 if frontier.startswith("max_x") else -1.0, 1.0 if frontier.endswith("max_y") else -1.0)
    good = [None if point is None else (signs[0] * point[0], signs[1] * point[1]) for point in points]
    return [one is not None and not any(other is not None and other != one and other[0] >= one[0] and other[1] >= one[1] for other in good) for one in good]
