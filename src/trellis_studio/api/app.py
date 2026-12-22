"""The app: its routes under `/api`, and the built frontend at every other path.

    uv run python -m trellis_studio.api                        # the preview, on port 8820
    uv run uvicorn trellis_studio.api:app --workers 1

One process serves it: the queue of runs and the thread that solves them are this process' own.

PORT: anyone who can reach the port can run a model and place a paper order, so it listens on this machine alone. Before
it is shared, put sign-in in front of it, take who is asking from that, and check it where a route runs or orders."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from http import HTTPStatus
from pathlib import Path
from typing import Any, override

from anyio import to_thread
from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.openapi.utils import get_openapi
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles
from pydantic.json_schema import models_json_schema
from starlette.exceptions import HTTPException
from starlette.types import Scope

from trellis_studio.api import problems
from trellis_studio.api.routes import diffs, models, orders, runs, sweeps
from trellis_studio.api.studio import Studio

ROOT = Path(__file__).resolve().parents[3]
STATE_DIR = ROOT / "state"
STATIC_DIR = ROOT / "dist"
DESCRIPTION = "Runs, analytics, sweeps, comparisons and paper orders for every installed Trellis model that describes its views."


def create_app(state_dir: Path, *, seed: bool = True, static_dir: Path | None = None) -> FastAPI:
    """The app over the records in `state_dir`, which it makes when it starts. With `seed`, an empty one is given a run of
    every model first. `static_dir` is a built frontend; without one there, only `/api` answers."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        app.state.studio = studio = await to_thread.run_sync(lambda: Studio.open(state_dir, seed=seed))
        try:
            yield
        finally:
            await to_thread.run_sync(studio.runner.close)

    app = StudioAPI(
        title="Trellis Studio",
        version="1",
        description=DESCRIPTION,
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        generate_unique_id_function=_operation_id,
    )
    problems.install(app)
    api = APIRouter(prefix="/api", responses=problems.answers(HTTPStatus.UNPROCESSABLE_CONTENT))
    for subject in (models, runs, sweeps, diffs, orders):
        api.include_router(subject.router)
    api.add_api_route("/{path:path}", _unknown, methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    app.include_router(api)
    if static_dir is not None and (static_dir / "index.html").is_file():
        app.mount("/", Frontend(directory=static_dir, html=True), name="frontend")
    return app


class StudioAPI(FastAPI):
    @override
    def openapi(self) -> dict[str, Any]:
        """The OpenAPI document, with the shape every error has."""
        if self.openapi_schema is None:
            document = get_openapi(title=self.title, version=self.version, description=self.description, routes=self.routes)
            _, shapes = models_json_schema([(problems.Problem, "serialization")], ref_template="#/components/schemas/{model}")
            document["components"]["schemas"] |= shapes["$defs"]
            self.openapi_schema = document
        return self.openapi_schema


class Frontend(StaticFiles):
    """A single-page app: a path that is no file is one of its own routes, so it gets the page."""

    @override
    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != HTTPStatus.NOT_FOUND or Path(path).suffix:
                raise
            return await super().get_response("index.html", scope)


def _operation_id(route: APIRoute) -> str:
    return route.name


def _unknown(request: Request) -> None:
    raise problems.not_found(f"There is no {request.method} {request.url.path}.")


app = create_app(STATE_DIR, static_dir=STATIC_DIR)
