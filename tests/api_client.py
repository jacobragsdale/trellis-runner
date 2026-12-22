"""The API as its tests call it: a client that launches a run, waits for it and reads its tables."""

import io
import time
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

import httpx
import pyarrow as pa
import pytest
from fastapi.testclient import TestClient
from helpers import frames

from trellis_studio import registry
from trellis_studio.registry import StudioModel

ARROW = "application/vnd.apache.arrow.stream"
PATIENCE = 120
"""Seconds to wait for a run or a sweep before calling it stuck."""


@dataclass(frozen=True)
class Api:
    http: TestClient

    def get(self, path: str, expect: int = 200, **params: object) -> Any:  # noqa: ANN401 -- the answer's JSON
        return self.answered(self.http.get(f"/api{path}", params={name: str(value) for name, value in params.items()}), expect)

    def post(self, path: str, body: Mapping[str, object] | None = None, expect: int = 200) -> Any:  # noqa: ANN401 -- as above
        return self.answered(self.http.post(f"/api{path}", json=body), expect)

    def answered(self, answer: httpx.Response, expect: int) -> Any:  # noqa: ANN401 -- as above
        assert answer.status_code == expect, answer.text[:2_000]
        if expect >= 400:
            assert answer.headers["content-type"] == "application/problem+json"
        return answer.json()

    def table(self, path: str, **params: object) -> pa.Table:
        answer = self.http.get(f"/api{path}", params={name: str(value) for name, value in params.items()})
        assert answer.status_code == 200, answer.text[:2_000]
        assert answer.headers["content-type"] == ARROW
        assert int(answer.headers["content-length"]) == len(answer.content)
        return pa.ipc.open_stream(io.BytesIO(answer.content)).read_all()

    # runs and sweeps

    def run(self, model_id: str, **body: object) -> dict[str, Any]:
        """A run launched and finished, as its page reads it."""
        return self.finished("/runs", self.post("/runs", {"model_id": model_id, **body}, 202)["id"])

    def sweep(self, **body: object) -> dict[str, Any]:
        return self.finished("/sweeps", self.post("/sweeps", body, 202)["id"])

    def finished(self, path: str, job_id: int) -> dict[str, Any]:
        end = time.monotonic() + PATIENCE
        while (found := self.get(f"{path}/{job_id}"))["status"] in {"Queued", "Running"}:
            assert time.monotonic() < end, f"{path}/{job_id} is still {found['status']}"
            time.sleep(0.02)
        return dict(found)

    def proposals(self, run_id: int, **params: object) -> list[dict[str, Any]]:
        """The first five hundred that match."""
        return list(self.get(f"/runs/{run_id}/proposals", 200, limit=500, **params)["items"])


class NewRuns:
    """Makes runs that no other test orders from, of a model's first few portfolios. The first is solved, and the rest replay it."""

    def __init__(self, api: Api) -> None:
        self.api = api
        self.first: dict[tuple[str, int], int] = {}

    def __call__(self, model_id: str = "taxable_cash", portfolios: int = 2) -> dict[str, Any]:
        given = model_id, portfolios
        ids = [str(portfolio) for portfolio in frames(model_id)["portfolios"]["portfolio_id"][:portfolios]]
        run = self.api.run(model_id, **({"replay_from_run_id": self.first[given]} if given in self.first else {"portfolios": ids}))
        self.first.setdefault(given, run["id"])
        return run


def ticket(proposal: Mapping[str, Any], **changed: object) -> dict[str, object]:
    """A proposal as an order for all of it at its own price, with some fields `changed`."""
    return {name: proposal[name] for name in ("portfolio_id", "proposal_id", "face_usd", "limit_price")} | changed


def pointers(problem: Mapping[str, Any]) -> list[str]:
    """The fields of the body a problem names."""
    return [error["pointer"] for error in problem["errors"]]


def install(monkeypatch: pytest.MonkeyPatch, model: StudioModel) -> None:
    """Have the registry find one more model for the length of a test."""
    known = registry.discover() | {model.model_id: model}
    monkeypatch.setattr(registry, "discover", lambda: known)


def copied(model_id: str, new_id: str, **hooks: object) -> StudioModel:
    """An installed model under another id, with some of its hooks replaced."""
    model = registry.find(model_id)
    return replace(model, model_id=new_id, trellis=replace(model.trellis, **hooks))
