"""Record a disposable local Runner for UI development. This creates a sweep and a paper order, and signs a
release check off.

python3 ui/e2e/serve.py 8821
uv run python ui/scripts/record_fixtures.py http://127.0.0.1:8821/api
"""

import json
import sys
import time
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

MODEL = "inst_allocator"
FIXTURES = Path(__file__).parents[1] / "fixtures"
RECORDED_AT = "2026-10-16T21:00:00Z"
ARROW = "application/vnd.apache.arrow.stream"

type Query = Mapping[str, str | int]


class Runner:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.names = set[str]()

    def post(self, path: str, body: object) -> Any:  # noqa: ANN401 -- the API's own JSON
        request = Request(f"{self.base}{path}", json.dumps(body).encode(), {"Content-Type": "application/json", "Idempotency-Key": uuid.uuid4().hex})  # noqa: S310 -- the address is the caller's
        with urlopen(request) as answer:  # noqa: S310 -- as above
            return json.load(answer)

    def read(self, path: str, query: Query | None = None) -> tuple[str, bytes]:
        with urlopen(f"{self.base}{path}{'' if query is None else f'?{urlencode(query)}'}") as answer:  # noqa: S310 -- as above
            return str(answer.headers.get_content_type()), bytes(answer.read())

    def json(self, path: str, query: Query | None = None) -> Any:  # noqa: ANN401 -- the API's own JSON
        return json.loads(self.read(path, query)[1])

    def record(self, operation: str, name: str, path: str, query: Query | None = None) -> None:
        """One request and its answer, in a file named after it."""
        media_type, body = self.read(path, query)
        request: dict[str, object] = {"method": "POST" if operation == "prepare_diff" else "GET", "path": path}
        if query is not None:
            request["query"] = {key: [str(value)] for key, value in query.items()}
        response: dict[str, object] = {"status": 200, "media_type": media_type}
        if media_type == ARROW:
            (FIXTURES / "data").mkdir(exist_ok=True)
            (FIXTURES / "data" / f"{name}.arrows").write_bytes(body)
            response["body_file"] = f"data/{name}.arrows"
        else:
            response["body"] = json.loads(body)
        fixture = {"format": "basis-ui-fixture/1", "operation_id": operation, "recorded_at": RECORDED_AT, "request": request, "response": response}
        (FIXTURES / f"{name}.json").write_text(json.dumps(fixture, indent=1, ensure_ascii=False) + "\n")
        if name in self.names:
            message = f"Two fixtures are named {name}."
            raise ValueError(message)
        self.names.add(name)


def record(runner: Runner) -> None:
    while any(runner.json("/health")[key] for key in ("active_jobs", "queued_jobs")):
        time.sleep(0.5)
    runs = runner.json("/runs", {"model_id": MODEL, "limit": 2})["items"]
    newest, before = runs[0]["id"], runs[1]["id"]
    sweep = _swept(runner, before)
    _ordered(runner, newest)
    _released(runner)
    spec = runner.json(f"/models/{MODEL}")["view_spec"]

    runner.record("list_models", "models", "/models")
    runner.record("get_model", "model", f"/models/{MODEL}")
    runner.record("list_runs", "runs", "/runs", {"limit": 50, "offset": 0})
    runner.record("list_runs", "model-runs", "/runs", {"limit": 200, "model_id": MODEL})
    runner.record("list_orders", "orders", "/orders", {"limit": 50, "offset": 0, "status": "Active"})
    runner.record("list_sweeps", "sweeps", "/sweeps", {"limit": 100, "model_id": MODEL})
    runner.record("get_sweep", "sweep", f"/sweeps/{sweep}")
    pair = {"base_run_id": before, "compare_run_id": newest}
    runner.post("/diffs?" + urlencode(pair), {})
    runner.record("prepare_diff", "diff", "/diffs", pair | {"limit": 1})
    for kind in ("breakdown", "trades"):
        runner.record("get_diff_analysis", f"diff-{kind}", "/diffs/analysis", pair | {"kind": kind})
    for name in ("model", "logs", "manifest"):
        runner.record("runner_" + name, "runner-" + name, f"/runs/{newest}/{name}")
    runner.record("get_run", "run", f"/runs/{newest}")
    for dataset in sorted({panel["dataset"] for view in spec["views"] for panel in view["panels"]}):
        runner.record("get_analysis", f"analysis-{dataset}", f"/runs/{newest}/analysis/{dataset}")
    last = runner.json(f"/runs/{newest}")["plan"]["waves"][-1][-1]["portfolio_ids"][-1]
    runner.record("get_state_before", "state-before", f"/runs/{newest}/state-before/{last}")
    runner.record("list_run_portfolios", "accepted", f"/runs/{newest}/portfolios", {"limit": 50, "status": "accepted"})
    runner.record("list_proposals", "proposals", f"/runs/{newest}/proposals", {"limit": 50, "offset": 0, "order_state": "all"})
    runner.record("list_proposals", "proposals-open", f"/runs/{newest}/proposals", {"limit": 1, "order_state": "unordered"})


def _released(runner: Runner) -> None:
    """The demo's two release checks: one that a fault stops, and one signed off, which only a signed record can show."""
    checks = {check["candidate"]["version"]: check for check in runner.json("/release-checks")["items"]}
    faulty, sound = (min(checks), max(checks))
    path = f"/release-checks/{checks[sound]['id']}"
    check = runner.json(path)
    if check["sign_off"] is None:
        places = [{name: item[name] for name in ("run_id", "portfolio_id")} for item in check["differences"]]
        runner.post(f"{path}/reviews", {"items": places, "decision": "expected", "note": "Fewer, larger purchases, as the release note says."})
        for item in check["checks"]:
            if item["asks"]:
                runner.post(f"{path}/answers", {"check_id": item["id"], "decision": "pass", "note": "Read and agreed."})
        runner.post(f"{path}/sign-off", {"note": "Ready for the next release window."})
    runner.record("get_release_check", "release-check-signed", path)
    runner.record("get_release_record", "release-record", f"{path}/record")

    path = f"/release-checks/{checks[faulty]['id']}"
    check = runner.json(path)
    runner.record("get_release_check", "release-check", path)
    runner.record("get_candidate_model", "release-model", f"{path}/model")
    runner.record("get_trial_source", "release-saved-run", f"{path}/saved-runs/{check['saved_runs'][-1]['run_id']}")
    runner.record("list_release_checks", "release-checks", "/release-checks")
    opened = runner.json("/release-checks")["startable"][0]
    runner.record("get_release_options", "release-options", "/release-checks/options", {"model_id": opened})


def _swept(runner: Runner, run_id: int) -> int:
    """A finished sweep of the model's own default param."""
    held = runner.json("/sweeps", {"model_id": MODEL})["items"]
    sweep = int(held[0]["id"] if held else runner.post("/sweeps", {"mode": "grid", "base_run_id": run_id, "param_name": "offer_share", "values": [0.4, 0.7, 1.0]})["id"])
    while runner.json(f"/sweeps/{sweep}")["status"] in {"Queued", "Running"}:
        time.sleep(0.5)
    return sweep


def _ordered(runner: Runner, run_id: int) -> None:
    """At least one active order."""
    if runner.json("/orders", {"status": "Active"})["active_count"] == 0:
        proposal = runner.json(f"/runs/{run_id}/proposals", {"limit": 1})["items"][0]
        ticket = {name: proposal[name] for name in ("portfolio_id", "proposal_id", "face_usd", "limit_price", "side")}
        runner.post("/orders", {"run_id": run_id, "tickets": [ticket]})


if __name__ == "__main__":
    record(Runner(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8821/api"))
