"""Sweeps: a saved run solved again under several sets of params, and a point of one made a run of its own."""

from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Path

from trellis_studio import registry
from trellis_studio.api import catalog, records
from trellis_studio.api.launch import checked_sweep, promoted
from trellis_studio.api.problems import answers
from trellis_studio.api.schemas import MAX_ID, Identifier, RecordId, RunReceipt, SweepDetail, SweepPage, SweepReceipt, SweepRequest
from trellis_studio.api.studio import CurrentStudio, Limit, Offset

router = APIRouter(prefix="/sweeps", tags=["sweeps"])
LAUNCH = answers(HTTPStatus.NOT_FOUND, HTTPStatus.CONFLICT, HTTPStatus.TOO_MANY_REQUESTS)


@router.get("")
def list_sweeps(studio: CurrentStudio, model_id: Identifier | None = None, base_run_id: RecordId | None = None, limit: Limit = 50, offset: Offset = 0) -> SweepPage:
    """Sweeps, newest first, without their points."""
    given = {"model_id": model_id, "base_run_id": base_run_id}
    wanted = {name: value for name, value in given.items() if value is not None}
    where = f" WHERE {' AND '.join(f'{name} = :{name}' for name in wanted)}" if wanted else ""
    with studio.db.read() as db:
        total = db.execute("SELECT COUNT(*) FROM sweeps").fetchone()[0]
        matching = db.execute(f"SELECT COUNT(*) FROM sweeps{where}", wanted).fetchone()[0]  # noqa: S608 -- the names are above, and every value is bound
        rows = db.execute(f"SELECT * FROM sweeps{where} ORDER BY id DESC LIMIT :limit OFFSET :offset", wanted | {"limit": limit, "offset": offset}).fetchall()  # noqa: S608 -- as above
    known = registry.discover()
    return SweepPage(items=[records.sweep_summary(known.get(row["model_id"]), row) for row in rows], total_count=total, filtered_count=matching, limit=limit, offset=offset)


@router.post("", status_code=HTTPStatus.ACCEPTED, responses=LAUNCH)
def create_sweep(request: SweepRequest, studio: CurrentStudio) -> SweepReceipt:
    """Queue a sweep of one param's values, or of the model's presets. Every variant is checked before it is queued."""
    return studio.runner.launch_sweep(checked_sweep(request, studio.db))


@router.get("/{sweep_id}", responses=answers(HTTPStatus.NOT_FOUND))
def get_sweep(sweep_id: RecordId, studio: CurrentStudio) -> SweepDetail:
    """A sweep, its points once it completes, and how its spec draws them."""
    with studio.db.read() as db:
        row = records.sweep_row(db, sweep_id)
        made = {place: run_id for place, run_id in db.execute("SELECT variant_index, MAX(id) FROM runs WHERE sweep_id = ? GROUP BY variant_index", (sweep_id,))}  # noqa: C416 -- a row is not a pair to `dict`
    return records.sweep_detail(catalog.find(row["model_id"]), row, made)


@router.post("/{sweep_id}/promote/{variant_index}", status_code=HTTPStatus.ACCEPTED, responses=LAUNCH)
def promote_sweep_point(sweep_id: RecordId, variant_index: Annotated[int, Path(ge=0, le=MAX_ID)], studio: CurrentStudio) -> RunReceipt:
    """Queue a full run of a point's exact params, on the sweep's own inputs: one to analyse and order from."""
    return studio.runner.launch(promoted(sweep_id, variant_index, studio.db))
