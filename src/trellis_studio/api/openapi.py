"""Write the API's OpenAPI document, from which a client's types are made. It needs no server and no state.

uv run python -m trellis_studio.api.openapi openapi.json
uv run python -m trellis_studio.api.openapi --without-prefix openapi.json    # for a client that adds /api itself"""

import argparse
import json
import sys
from http import HTTPStatus
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.openapi.utils import get_openapi

from trellis_studio.api import problems, schemas
from trellis_studio.api.app import app

PREFIX = "/api"


def runner_routes() -> APIRouter:
    """Schema only. The additional operations are served by the Rust binary."""
    router = APIRouter(prefix="/api/runs/{run_id}", responses=problems.answers(HTTPStatus.UNPROCESSABLE_CONTENT))

    def operation(run_id: int) -> None:
        raise NotImplementedError

    for name, response in [("model", schemas.ModelDetail), ("manifest", schemas.RunFiles), ("logs", schemas.RunLog), ("cancel", schemas.Cancellation)]:
        router.add_api_route(
            "/" + name,
            operation,
            methods=["POST" if name == "cancel" else "GET"],
            operation_id="runner_" + name,
            response_model=response,
            status_code=202 if name == "cancel" else 200,
            response_model_exclude_unset=True,
        )
    return router


def document(*, prefix: bool = True, runner: bool = False) -> dict[str, Any]:
    """The document, its paths as they are served or, without `prefix`, as a client whose base URL is `/api` asks."""
    found = app.openapi()
    if runner:
        extra = get_openapi(title=app.title, version=app.version, routes=runner_routes().routes)
        found = found | {"paths": found["paths"] | extra["paths"], "components": {"schemas": found["components"]["schemas"] | extra["components"]["schemas"]}}
    return found if prefix else found | {"paths": {path.removeprefix(PREFIX): operations for path, operations in found["paths"].items()}}


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m trellis_studio.api.openapi", description="Write the API's OpenAPI document.")
    parser.add_argument("path", nargs="?", type=Path, help="the file to write (default: standard output)")
    parser.add_argument("--without-prefix", action="store_true", help=f"leave {PREFIX} off every path")
    parser.add_argument("--runner", action="store_true", help="include the runner operations for the shared UI client")
    options = parser.parse_args(arguments)
    text = json.dumps(document(prefix=not options.without_prefix, runner=options.runner), indent=2) + "\n"
    if options.path is None:
        sys.stdout.write(text)
    else:
        options.path.write_text(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
