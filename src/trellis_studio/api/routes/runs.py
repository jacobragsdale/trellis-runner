"""Runs: launching and replaying them, and reading what a finished one decided."""

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Query, Response
from fastapi.responses import StreamingResponse

from trellis_studio.api import catalog, inspecting, records
from trellis_studio.api.arrow_ipc import ARROW_ANSWER, ArrowResponse
from trellis_studio.api.blotter import ProposalFilter, orders_of
from trellis_studio.api.launch import checked_run
from trellis_studio.api.problems import answers
from trellis_studio.api.schemas import (
    Identifier,
    OrderState,
    PortfolioResultPage,
    PortfolioStatus,
    ProposalPage,
    RecordId,
    RunDetail,
    RunPage,
    RunReceipt,
    RunRequest,
    RunStatus,
    StateBefore,
)
from trellis_studio.api.studio import CurrentStudio, Limit, Offset, Search, Sort
from trellis_studio.views.spec import Side

UNREADY = answers(HTTPStatus.NOT_FOUND, HTTPStatus.CONFLICT)
router = APIRouter(prefix="/runs", tags=["runs"])


@router.get("")
def list_runs(
    studio: CurrentStudio, *, model_id: Identifier | None = None, status: RunStatus | None = None, search: Search = None, limit: Limit = 50, offset: Offset = 0
) -> RunPage:
    """Runs, newest first, with their headline numbers and none of their proposals. `search` looks in a run's code and label."""
    given = {"model_id": model_id, "status": status}
    wanted = {name: value for name, value in given.items() if value is not None}
    clauses = [f"runs.{name} = :{name}" for name in wanted]
    if search is not None:
        clauses.append("instr(casefold(printf('TS-%04d ', runs.id) || runs.label), :search) > 0")
        wanted["search"] = search.casefold()
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    with studio.db.read() as db:
        total = db.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
        matching = db.execute(f"SELECT COUNT(*) FROM runs{where}", wanted).fetchone()[0]  # noqa: S608 -- the names are above, and every value is bound
        rows = db.execute(f"{records.SELECT_RUNS}{where} ORDER BY runs.id DESC LIMIT :limit OFFSET :offset", wanted | {"limit": limit, "offset": offset}).fetchall()
    return RunPage(items=[records.run_summary(row) for row in rows], total_count=total, filtered_count=matching, limit=limit, offset=offset)


@router.post("", status_code=HTTPStatus.ACCEPTED, responses=answers(HTTPStatus.NOT_FOUND, HTTPStatus.CONFLICT, HTTPStatus.TOO_MANY_REQUESTS))
def create_run(request: RunRequest, studio: CurrentStudio) -> RunReceipt:
    """Queue a run, or a replay of one with other params. Read the run until its status is no longer `Queued` or `Running`."""
    return studio.runner.launch(checked_run(request, studio.books, studio.db))


@router.get("/{run_id}", responses=answers(HTTPStatus.NOT_FOUND))
def get_run(run_id: RecordId, studio: CurrentStudio) -> RunDetail:
    """A run whole: its headline numbers against their references, its rules, its plan and why it turned portfolios down."""
    with studio.db.read() as db:
        return records.run_detail(records.run_row(db, run_id))


@router.get("/{run_id}/portfolios", responses=UNREADY)
def list_run_portfolios(
    run_id: RecordId, studio: CurrentStudio, *, status: PortfolioStatus | None = None, search: Search = None, sort: Sort = None, limit: Limit = 100, offset: Offset = 0
) -> PortfolioResultPage:
    """How each portfolio of the run ended. `sort` takes a field or any metric of the model."""
    run, blotter = studio.blotter(run_id)
    results = inspecting.portfolio_results(run.model, studio.snapshots.open(run.snapshot_id), blotter.rows)
    return inspecting.portfolio_page(run.model, results, status=status, search=search, sort=sort, limit=limit, offset=offset)


PortfolioId = Annotated[str | None, Query(max_length=64, description="One portfolio's proposals.")]


@router.get("/{run_id}/proposals", responses=UNREADY)
def list_proposals(
    run_id: RecordId,
    studio: CurrentStudio,
    *,
    portfolio_id: PortfolioId = None,
    side: Side | None = None,
    search: Search = None,
    order_state: OrderState = "all",
    sort: Sort = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> ProposalPage:
    """The run's proposed trades and what has been ordered of each. `sort` takes any column of the spec's blotter dataset."""
    _, blotter = studio.blotter(run_id)
    with studio.db.read() as db:
        orders = orders_of(db, run_id)
    found = blotter.matching(ProposalFilter(portfolio_id=portfolio_id, side=side, search=search, order_state=order_state), orders)
    return blotter.page(blotter.ordered_by(found, sort), limit=limit, offset=offset)


@router.get("/{run_id}/proposals.csv", responses=UNREADY | {200: {"description": "A CSV file", "content": {"text/csv": {"schema": {"type": "string"}}}}}, response_class=Response)
def download_proposals(
    run_id: RecordId,
    studio: CurrentStudio,
    *,
    portfolio_id: PortfolioId = None,
    side: Side | None = None,
    search: Search = None,
    order_state: OrderState = "all",
    sort: Sort = None,
) -> StreamingResponse:
    """Every proposal that matches the same filters, as a CSV file."""
    run, blotter = studio.blotter(run_id)
    with studio.db.read() as db:
        orders = orders_of(db, run_id)
    found = blotter.ordered_by(blotter.matching(ProposalFilter(portfolio_id=portfolio_id, side=side, search=search, order_state=order_state), orders), sort)
    return StreamingResponse(blotter.csv(found), media_type="text/csv", headers=_attachment(f"{run.detail.code}-{run.model.model_id}-proposals.csv"))


@router.get("/{run_id}/snapshot", responses=UNREADY)
def download_snapshot(run_id: RecordId, studio: CurrentStudio, response: Response) -> inspecting.SnapshotFile:
    """The saved run as one JSON file: all that was asked and decided of it, and the first rows of each table."""
    run = studio.solved(run_id)
    response.headers.update(_attachment(f"{run.detail.code}-{run.model.model_id}.json"))
    return inspecting.snapshot_file(run.detail, studio.snapshots.open(run.snapshot_id))


@router.get("/{run_id}/state-before/{portfolio_id}", responses=UNREADY | answers(HTTPStatus.BAD_REQUEST))
def get_state_before(run_id: RecordId, portfolio_id: str, studio: CurrentStudio) -> StateBefore:
    """What a stateful model's portfolios shared, as it stood when this one's turn came. A 400 for a model without state."""
    with studio.db.read() as db:
        model = catalog.find(records.run_row(db, run_id)["model_id"])
    inspecting.needs_state(model)
    return inspecting.state_before(model, studio.snapshots, run_id, studio.solved(run_id).snapshot_id, portfolio_id)


@router.get("/{run_id}/analysis/{dataset}", responses=UNREADY | ARROW_ANSWER, response_class=ArrowResponse)
def get_analysis(run_id: RecordId, dataset: str, studio: CurrentStudio) -> ArrowResponse:
    """One of the tables the model's spec draws, whole, as an Arrow IPC stream. A finished run's never changes."""
    run = studio.solved(run_id)
    return ArrowResponse(studio.snapshots.stream(run.model, run_id, run.snapshot_id, dataset))


def _attachment(name: str) -> dict[str, str]:
    return {"Content-Disposition": f'attachment; filename="{name}"'}
