"""How the API says no: RFC 9457 problem details, which `@basis/ui` reads. `detail` is a sentence for the user, and a 422's
`errors` name each field at fault, by a JSON pointer into the body or by a parameter's name."""

from collections.abc import Sequence
from http import HTTPStatus

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException

MEDIA_TYPE = "application/problem+json"


class FieldProblem(BaseModel):
    """One field at fault: `pointer` names one of the body, such as `#/tickets/2/face_usd`, and `parameter` one of the URL."""

    detail: str
    pointer: str | None = None
    parameter: str | None = None


class Problem(BaseModel):
    """What every error answers with, as `application/problem+json`."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    type: str
    """The kind of problem, for code to branch on: `not-found`, `conflict`, `invalid-request`, `queue-full`, `bad-request`, `internal-error`."""
    title: str
    status: int
    detail: str
    """What went wrong with this request, in a sentence."""
    errors: list[FieldProblem] = []
    """The fields at fault, for a 422 that names any."""


class RefusedError(Exception):
    """A request the API turns down. Raise one anywhere under a route."""

    def __init__(self, status: HTTPStatus, detail: str, *, kind: str, errors: Sequence[FieldProblem] = ()) -> None:
        super().__init__(detail)
        self.problem = Problem(type=kind, title=status.phrase, status=status, detail=detail, errors=list(errors))


def not_found(detail: str) -> RefusedError:
    return RefusedError(HTTPStatus.NOT_FOUND, detail, kind="not-found")


def conflict(detail: str, errors: Sequence[FieldProblem] = ()) -> RefusedError:
    return RefusedError(HTTPStatus.CONFLICT, detail, kind="conflict", errors=errors)


def invalid(detail: str, errors: Sequence[FieldProblem] = ()) -> RefusedError:
    return RefusedError(HTTPStatus.UNPROCESSABLE_CONTENT, detail, kind="invalid-request", errors=errors)


def bad_request(detail: str) -> RefusedError:
    return RefusedError(HTTPStatus.BAD_REQUEST, detail, kind="bad-request")


def queue_full(detail: str) -> RefusedError:
    return RefusedError(HTTPStatus.TOO_MANY_REQUESTS, detail, kind="queue-full")


def pointer(*path: str | int) -> str:
    """The JSON pointer to a field of the body, in URI fragment form."""
    return "#" + "".join("/" + str(part).replace("~", "~0").replace("/", "~1") for part in path)


def answers(*statuses: HTTPStatus) -> dict[int | str, dict[str, object]]:
    """The `responses` of a route that can refuse with `statuses`, for its OpenAPI document."""
    return {int(status): {"description": status.phrase, "content": {MEDIA_TYPE: {"schema": {"$ref": "#/components/schemas/Problem"}}}} for status in statuses}


def install(app: FastAPI) -> None:
    """Answer every error of `app` with problem details."""
    app.add_exception_handler(RefusedError, _refused)
    app.add_exception_handler(HTTPException, _http)
    app.add_exception_handler(RequestValidationError, _malformed)
    app.add_exception_handler(Exception, _broken)


def _answer(problem: Problem, headers: dict[str, str] | None = None) -> Response:
    return Response(problem.model_dump_json(exclude_none=True), status_code=problem.status, media_type=MEDIA_TYPE, headers=headers)


def _refused(_: Request, error: Exception) -> Response:
    if not isinstance(error, RefusedError):
        raise error
    return _answer(error.problem)


def _http(_: Request, error: Exception) -> Response:
    if not isinstance(error, HTTPException):
        raise error
    status = HTTPStatus(error.status_code)
    return _answer(Problem(type=status.phrase.lower().replace(" ", "-"), title=status.phrase, status=status, detail=str(error.detail)), dict(error.headers or {}))


def _broken(_: Request, __: Exception) -> Response:
    """A bug. The server still logs its traceback; the answer says only that there was one."""
    status = HTTPStatus.INTERNAL_SERVER_ERROR
    return _answer(Problem(type="internal-error", title=status.phrase, status=status, detail="The studio hit an error of its own. Its log says what."))


def _malformed(_: Request, error: Exception) -> Response:
    """A request whose body or parameters are not of the shape the route takes."""
    if not isinstance(error, RequestValidationError):
        raise error
    found = []
    for item in error.errors():
        where, *path = item["loc"]
        found.append(
            FieldProblem(detail=item["msg"], pointer=pointer(*path)) if where == "body" else FieldProblem(detail=item["msg"], parameter=".".join(str(part) for part in path))
        )
    first = found[0]
    named = first.parameter or (first.pointer or "#").removeprefix("#/").replace("/", ".")
    more = f" ({len(found) - 1} more)" if len(found) > 1 else ""
    return _answer(Problem(type="invalid-request", title=HTTPStatus.UNPROCESSABLE_CONTENT.phrase, status=422, detail=f"{named}: {first.detail}{more}", errors=found))
