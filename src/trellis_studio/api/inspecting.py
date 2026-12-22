"""Looking into one saved run: each portfolio's outcome, what a stateful model had left when a portfolio's turn came, and the
whole run as a JSON file small enough to open."""

import dataclasses
from typing import cast

import pandas as pd
import trellis
from fi_core import logs
from pydantic import JsonValue, TypeAdapter
from trellis.plan import Plan

from trellis_studio.api import problems, rollups
from trellis_studio.api.rollups import plain
from trellis_studio.api.schemas import Answer, PortfolioResult, PortfolioResultPage, PortfolioStatus, RunDetail, SharedResource, StateBefore
from trellis_studio.api.snapshots import Snapshots
from trellis_studio.registry import StudioModel

SAVED_ROWS = 200
"""The rows of each table a snapshot's JSON holds; its Arrow stream and CSV hold them all."""
_JSON = TypeAdapter(JsonValue)


# portfolios


def portfolio_results(model: StudioModel, run: trellis.OpenedRun, trades: pd.DataFrame) -> list[PortfolioResult]:
    """Every portfolio of the run, in its order."""
    reasons: dict[str, list[str]] = {}
    for portfolio, reason in zip(run.reasons["portfolio_id"].astype(str), run.reasons["reason"].astype(str), strict=True):
        reasons.setdefault(portfolio, []).append(reason)
    metrics: dict[str, dict[str, float | None]] = {}
    for portfolio, metric, value in zip(run.metrics["portfolio_id"].astype(str), run.metrics["metric"].astype(str), run.metrics["value"], strict=True):
        metrics.setdefault(portfolio, {})[metric] = rollups.finite(value)
    totals = trades.groupby("portfolio_id", observed=True)["face_usd"].agg(["size", "sum"])
    counted = {str(portfolio): (int(size), float(face)) for portfolio, size, face in totals.itertuples(name=None)}
    declared = model.trellis.metrics
    names = [] if declared is None else list(declared.model_fields)
    found = []
    for portfolio, status, seconds in zip(run.portfolios["portfolio_id"].astype(str), run.portfolios["status"].astype(str), run.portfolios["seconds"], strict=True):
        why, (count, face) = reasons.get(portfolio, []), counted.get(portfolio, (0, 0.0))
        outcome: PortfolioStatus = "accepted" if status == "accepted" else "fault" if rollups.is_fault(why) else "rejected"
        reported = metrics.get(portfolio, {})
        found.append(
            PortfolioResult(
                portfolio_id=portfolio,
                status=outcome,
                is_fault=outcome == "fault",
                reasons=why,
                metrics={name: reported.get(name) for name in names} if reported else {},
                proposal_count=count,
                gross_face_usd=face,
                seconds=float(seconds),
            )
        )
    return found


def portfolio_page(
    model: StudioModel, results: list[PortfolioResult], *, status: PortfolioStatus | None, search: str | None, sort: str | None, limit: int, offset: int
) -> PortfolioResultPage:
    found = [one for one in results if status is None or one.status == status]
    if search is not None:
        text = search.casefold()
        found = [one for one in found if text in one.portfolio_id.casefold() or any(text in reason.casefold() for reason in one.reasons)]
    if sort is not None:
        found = _sorted(model, found, sort)
    return PortfolioResultPage(items=found[offset : offset + limit], total_count=len(results), filtered_count=len(found), limit=limit, offset=offset)


def _sorted(model: StudioModel, results: list[PortfolioResult], sort: str) -> list[PortfolioResult]:
    """By a field or a metric, descending when its name starts with `-`; a portfolio without the metric comes last."""
    name = sort.removeprefix("-")
    fields = ("portfolio_id", "status", "proposal_count", "gross_face_usd", "seconds")
    metrics = () if model.trellis.metrics is None else tuple(model.trellis.metrics.model_fields)
    if name not in (*fields, *metrics):
        raise problems.invalid(f"Portfolios cannot be sorted by {name!r}.", [problems.FieldProblem(detail=f"Sort by one of {', '.join((*fields, *metrics))}.", parameter="sort")])

    def value(one: PortfolioResult) -> str | float | None:
        return cast("str | float", getattr(one, name)) if name in fields else one.metrics.get(name)

    held = [(one, found) for one in results if (found := value(one)) is not None]
    ordered = [one for one, _ in sorted(held, key=lambda pair: pair[1], reverse=sort.startswith("-"))]
    return ordered + [one for one in results if value(one) is None]


# state


def needs_state(model: StudioModel) -> None:
    if not model.trellis.uses_state:
        raise problems.bad_request(f"{model.model_id} keeps no state between portfolios: each is decided on its own.")


def state_before(model: StudioModel, snapshots: Snapshots, run_id: int, snapshot_id: str, portfolio_id: str) -> StateBefore:
    """What the run's portfolios shared, as it stood when this one's turn came: rebuilt from the saved decisions before it,
    without solving."""
    needs_state(model)
    run = snapshots.open(snapshot_id)
    if portfolio_id not in run.info.portfolios:
        raise problems.not_found(f"This run has no {model.spec.portfolio_noun} {portfolio_id!r}.")
    plan = run.info.plan
    step = None if plan is None else next((leaf for leaf in plan.leaves() if portfolio_id in leaf.portfolios()), None)
    if plan is None or step is None:
        raise problems.conflict(f"{portfolio_id} was turned down before the run was planned, so it saw no state.")
    path = str(snapshots.path(snapshot_id))
    try:
        state, first = (trellis.state_before(model.trellis, path, portfolio_id=one, env_file=None) for one in (portfolio_id, next(plan.leaves()).portfolios()[0]))
    finally:
        logs.unbind("run_id", "model")
    began = {resource.id: resource.amount for resource in model.resources(run, first)}
    waves = plan.steps if plan.kind == "series" else (plan,)
    return StateBefore(
        run_id=run_id,
        portfolio_id=portfolio_id,
        wave=next(number for number, wave in enumerate(waves, 1) if step in tuple(wave.leaves())),
        group_id=step.id if step.kind == "group" else None,
        decided_before=_accepted_before(plan, step, run),
        resources=[SharedResource(id=one.id, label=one.label, unit=one.unit, at_start=began.get(one.id, one.amount), left=one.amount) for one in model.resources(run, state)],
        state=_as_json(state),
    )


def _accepted_before(plan: Plan, step: Plan, run: trellis.OpenedRun) -> list[str]:
    accepted = set(run.portfolios.loc[run.portfolios["status"] == "accepted", "portfolio_id"].astype(str))
    return [portfolio for leaf in plan.predecessors(step) for portfolio in leaf.portfolios() if portfolio in accepted]


def _as_json(state: object) -> JsonValue:
    """A state object, which is the model's own class, as JSON."""
    held = dataclasses.asdict(state) if dataclasses.is_dataclass(state) and not isinstance(state, type) else state
    return _JSON.validate_json(TypeAdapter(object).dump_json(held, fallback=str))


# the whole run as one file


class SavedTable(Answer):
    row_count: int
    truncated: bool
    """There are more rows than are here."""
    columns: list[str]
    rows: list[dict[str, JsonValue]]


class SnapshotFile(Answer):
    """A saved run as one JSON document: what was asked and what came of it, whole, and the first rows of every table."""

    run: RunDetail
    manifest: JsonValue
    """Trellis' own record: the code, params, data sources and plan of the run."""
    inputs: dict[str, SavedTable]
    results: dict[str, SavedTable]
    """Every table the model returned, for accepted and rejected portfolios alike."""
    portfolios: SavedTable
    reasons: SavedTable


def snapshot_file(detail: RunDetail, run: trellis.OpenedRun) -> SnapshotFile:
    return SnapshotFile(
        run=detail,
        manifest=run.info.model_dump(mode="json"),
        inputs={name: _saved_table(frame) for name, frame in run.inputs.items()},
        results={name: _saved_table(run.all[name]) for name in run.all},
        portfolios=_saved_table(run.portfolios),
        reasons=_saved_table(run.reasons),
    )


def _saved_table(frame: pd.DataFrame) -> SavedTable:
    columns = [str(name) for name in frame.columns]
    rows = [{name: plain(value) for name, value in zip(columns, values, strict=True)} for values in frame.head(SAVED_ROWS).itertuples(index=False, name=None)]
    return SavedTable(row_count=len(frame), truncated=len(frame) > SAVED_ROWS, columns=columns, rows=rows)
