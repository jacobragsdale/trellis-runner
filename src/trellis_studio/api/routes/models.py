"""The catalogue: every model the registry finds, its views, its portfolios and a check of its params."""

from http import HTTPStatus
from typing import cast

import trellis
from fastapi import APIRouter
from pydantic import JsonValue

from trellis_studio import registry
from trellis_studio.api import catalog, records
from trellis_studio.api.catalog import ParamsError
from trellis_studio.api.problems import answers
from trellis_studio.api.runner import jobs
from trellis_studio.api.schemas import Health, ModelDetail, ModelEntry, ParamsCandidate, ParamsVerdict, PortfolioPage
from trellis_studio.api.studio import CurrentStudio, Limit, Offset, Search

SAMPLE = 20
UNREADY = answers(HTTPStatus.NOT_FOUND, HTTPStatus.CONFLICT)
router = APIRouter(tags=["models"])


@router.get("/health")
def get_health(studio: CurrentStudio) -> Health:
    """Whether the server is up, and what it is solving."""
    with studio.db.read() as db:
        running, queued = jobs(db)
    return Health(trellis_version=trellis.__version__, model_count=len(registry.model_ids()), active_jobs=running, queued_jobs=queued)


@router.get("/models")
def list_models(studio: CurrentStudio) -> list[ModelEntry]:
    """Every model there is to run, with its latest run."""
    with studio.db.read() as db:
        newest = db.execute(f"{records.SELECT_RUNS} JOIN (SELECT MAX(id) AS id FROM runs GROUP BY model_id) AS newest ON newest.id = runs.id").fetchall()  # noqa: S608 -- a constant
        counted = db.execute("SELECT model_id, COUNT(*), SUM(status IN ('Completed', 'Partial')) FROM runs GROUP BY model_id").fetchall()
    latest = {row["model_id"]: records.run_summary(row) for row in newest}
    counts = {model_id: (runs, completed) for model_id, runs, completed in counted}
    entries = []
    for summary in registry.catalog():
        runs, completed = counts.get(summary.model_id, (0, 0))
        entries.append(ModelEntry(**dict(summary), latest_run=latest.get(summary.model_id), run_count=runs, completed_run_count=completed))
    return entries


@router.get("/models/{model_id}", responses=UNREADY)
def get_model(model_id: str, studio: CurrentStudio) -> ModelDetail:
    """One model, with the spec its whole workspace is drawn from."""
    model = catalog.find(model_id)
    book = studio.books.of(model)
    return ModelDetail(
        summary=model.summary,
        view_spec=model.spec,
        trellis_schema=cast("dict[str, JsonValue]", cast("object", registry.describe(model_id))),
        presets=list(registry.presets(model_id)),
        as_of_date=book.as_of_date,
        portfolio_count=len(book.portfolios),
        sample_portfolios=list(book.portfolios[:SAMPLE]),
    )


@router.get("/models/{model_id}/portfolios", responses=UNREADY)
def list_model_portfolios(model_id: str, studio: CurrentStudio, search: Search = None, limit: Limit = 100, offset: Offset = 0) -> PortfolioPage:
    """The portfolios the model can be run on, for a run of some of them."""
    portfolios = studio.books.of(catalog.find(model_id)).portfolios
    found = [portfolio for portfolio in portfolios if search is None or catalog.matches(portfolio, search)]
    return PortfolioPage(items=found[offset : offset + limit], total_count=len(portfolios), filtered_count=len(found), limit=limit, offset=offset)


@router.post("/models/{model_id}/validate-params", responses=answers(HTTPStatus.NOT_FOUND))
def validate_params(model_id: str, candidate: ParamsCandidate) -> ParamsVerdict:
    """Whether a run would take these params, and as what: a form checks itself with this as it changes."""
    model = catalog.find(model_id)
    base = catalog.preset_params(model, candidate.preset_id)
    try:
        params = catalog.normalized(model, catalog.overlaid(base, candidate.params))
    except ParamsError as error:
        return ParamsVerdict(valid=False, normalized_params=None, field_errors=error.problems)
    return ParamsVerdict(valid=True, normalized_params=params, field_errors=[])
