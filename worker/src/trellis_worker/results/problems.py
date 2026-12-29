"""How the API says no: RFC 9457 problem details, which `@basis/ui` reads. `detail` is a sentence for the user, and a 422's
`errors` name each field at fault, by a JSON pointer into the body or by a parameter's name."""

from collections.abc import Sequence
from http import HTTPStatus

from pydantic import BaseModel, ConfigDict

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
