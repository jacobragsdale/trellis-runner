"""The server around the endpoints: its records over a restart, its queue, the frontend beside it and its own document."""

import json
import re
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
from api_client import Api, copied, install
from fastapi.testclient import TestClient
from helpers import MODELS
from pydantic import JsonValue

import trellis_studio.api
from trellis_studio import registry
from trellis_studio.api import catalog, create_app, rollups, seeding
from trellis_studio.api.app import ROOT
from trellis_studio.api.db import Database, now
from trellis_studio.api.openapi import document, main

type RunOf = Callable[..., dict[str, Any]]


def test_the_api_names_no_model() -> None:
    folder = Path(str(trellis_studio.api.__file__)).parent
    named = [f"{path.name}: {model_id}" for path in folder.rglob("*.py") for model_id in MODELS if model_id in path.read_text()]
    assert named == []


def test_importing_the_app_writes_nothing() -> None:
    code = "import pathlib, trellis_studio.api as api; from trellis_studio.api.app import STATE_DIR; print(STATE_DIR.exists(), api.app.title)"
    before = (Path(__file__).parents[2] / "state").exists()
    done = subprocess.run([sys.executable, "-c", code], check=True, capture_output=True, text=True)
    assert done.stdout.split(maxsplit=1) == [str(before), "Trellis Studio\n"]


# over a restart


def test_a_restart_fails_what_was_unfinished(tmp_path: Path) -> None:
    with TestClient(create_app(tmp_path, seed=False)) as client:
        done = Api(client).run("taxable_cash")
        api = Api(client)
        ordered = api.post("/orders/from-filter", {"run_id": done["id"]}, 201)["ticket_count"]
    connection = sqlite3.connect(tmp_path / "studio.db")
    connection.execute(
        "INSERT INTO runs (model_id, label, params, as_of_date, status, created_at, portfolio_count) VALUES ('taxable_cash', 'a', '{}', '2026-10-16', 'Queued', ?, 1)", (now(),)
    )
    connection.execute(
        "INSERT INTO runs (model_id, label, params, as_of_date, status, created_at, portfolio_count) VALUES ('taxable_cash', 'b', '{}', '2026-10-16', 'Running', ?, 1)", (now(),)
    )
    connection.execute("INSERT INTO sweeps (model_id, base_run_id, mode, variants, status, created_at) VALUES ('taxable_cash', 1, 'presets', '[]', 'Running', ?)", (now(),))
    connection.commit()
    connection.close()
    with TestClient(create_app(tmp_path, seed=False)) as client:
        api = Api(client)
        runs = api.get("/runs")["items"]
        assert [run["status"] for run in runs] == ["Failed", "Failed", "Completed"]
        assert all(run["message"] and run["finished_at"] for run in runs[:2])
        assert api.get("/sweeps/1")["status"] == "Failed"
        assert api.get("/health") | {"trellis_version": ""} == {"status": "ok", "trellis_version": "", "model_count": len(MODELS), "active_jobs": 0, "queued_jobs": 0}
        assert api.get(f"/runs/{done['id']}")["active_order_count"] == ordered
        assert api.proposals(done["id"], order_state="unordered") == []


def test_seeding_takes_up_where_it_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(seeding, "wanted", lambda: [("taxable_cash", "default"), ("taxable_cash", "carry")])
    with TestClient(create_app(tmp_path)) as client:
        runs = Api(client).get("/runs")["items"]
        assert [(run["preset_id"], run["status"]) for run in runs] == [("carry", "Completed"), ("default", "Completed")]
    connection = sqlite3.connect(tmp_path / "studio.db")
    connection.execute("UPDATE runs SET status = 'Running', snapshot_id = NULL WHERE preset_id = 'carry'")  # as if stopped there
    connection.commit()
    connection.close()
    with TestClient(create_app(tmp_path)) as client:
        runs = Api(client).get("/runs")["items"]
        assert [(run["preset_id"], run["status"]) for run in runs] == [("carry", "Completed"), ("default", "Completed")]


def test_records_of_another_version_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "studio.db"
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA user_version = 99")
    connection.close()
    with pytest.raises(RuntimeError, match="version 99"):
        Database(path).create()


def test_a_run_recorded_before_a_spec_changed_reads_in_its_present_words() -> None:
    spec = registry.view_spec("taxable_cash")
    kpi = next(kpi for kpi in spec.kpis if kpi.reference is not None and kpi.reference.comparison == "was")
    old: dict[str, JsonValue] = {"key": kpi.key, "label": "An old name", "format": {"kind": "number"}, "good": "up", "help": "", "value": 0.004, "reference_label": "Before"}
    old |= {"reference_value": 0.001, "reference_comparison": "at_most", "reference_status": "fail"}
    new, gone = rollups.restated(spec, [old, old | {"key": "no_longer_a_kpi"}])
    assert (new.label, new.format, new.reference_comparison, new.reference_status) == (kpi.label, kpi.format, "was", None)
    assert new.reference_delta == pytest.approx(0.003)
    assert (gone.label, gone.reference_status, gone.reference_delta) == ("An old name", "fail", None)
    assert rollups.restated(None, [old])[0].label == "An old name"


def test_the_records_are_kept_as_promised(tmp_path: Path) -> None:
    db = Database(tmp_path / "studio.db")
    db.create()
    with db.read() as connection:
        found = {name: connection.execute(f"PRAGMA {name}").fetchone()[0] for name in ("journal_mode", "synchronous", "busy_timeout", "foreign_keys")}
    assert found == {"journal_mode": "wal", "synchronous": 1, "busy_timeout": 10_000, "foreign_keys": 1}
    with pytest.raises(sqlite3.IntegrityError), db.write() as connection:
        connection.executemany("INSERT INTO seeds (model_id, preset_id, run_id) VALUES (?, ?, ?)", [("a", "b", None), ("c", "d", 12345)])
    with db.read() as connection:
        assert connection.execute("SELECT COUNT(*) FROM seeds").fetchone()[0] == 0, "half of a failed write stood"


# the queue


def test_a_full_queue_says_try_later(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gate = threading.Event()
    solve = registry.find("taxable_cash").trellis.solve
    assert solve is not None

    def waits(*given: object, **named: object) -> object:
        gate.wait(30)
        return solve(*given, **named)

    install(monkeypatch, copied("taxable_cash", "contoso_slow", solve=waits))
    one = [catalog.Books().of(registry.find("taxable_cash")).ids[0]]
    with TestClient(create_app(tmp_path, seed=False)) as client:
        api = Api(client)
        try:
            ids = [api.post("/runs", {"model_id": "contoso_slow", "portfolios": one}, 202)["id"] for _ in range(8)]
            assert "Try again" in api.post("/runs", {"model_id": "contoso_slow"}, 429)["detail"]
            while api.get("/health")["active_jobs"] == 0:
                time.sleep(0.01)
            health = api.get("/health")
            assert (health["active_jobs"], health["queued_jobs"]) == (1, 7)
            assert api.get(f"/runs/{ids[-1]}/proposals", 409)["detail"].endswith("it is queued.")
        finally:
            gate.set()
        assert [api.finished("/runs", run_id)["status"] for run_id in ids] == ["Completed"] * 8
        api.post("/runs", {"model_id": "contoso_slow", "portfolios": one}, 202)


# beside the API


def test_the_frontend_is_served_without_hiding_the_api(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<title>Studio</title>")
    (dist / "assets" / "app.js").write_text("export {}")
    with TestClient(create_app(tmp_path / "state", seed=False, static_dir=dist)) as client:
        for path in ("/", "/models/anything", "/runs/12"):
            assert "<title>Studio" in client.get(path).text, path
        assert "javascript" in client.get("/assets/app.js").headers["content-type"]
        assert client.get("/assets/gone.js").status_code == 404
        missing = client.get("/api/nope")
        assert (missing.status_code, missing.headers["content-type"]) == (404, "application/problem+json")
        assert client.get("/api/health").json()["status"] == "ok"


def test_without_a_frontend_only_the_api_answers(api: Api) -> None:
    assert api.http.get("/").status_code == 404
    api.get("/nope", 404)
    assert api.http.delete("/api/runs").status_code in {404, 405}


def test_the_document_is_fit_to_make_a_client_from(api: Api, tmp_path: Path) -> None:
    served = api.http.get("/api/openapi.json").json()
    operations = [operation for path in served["paths"].values() for operation in path.values()]
    ids = [operation["operationId"] for operation in operations]
    assert len(set(ids)) == len(ids)
    assert all(re.fullmatch(r"[a-z]+(_[a-z]+)*", one) for one in ids), "an operation's id is not a clean name"
    assert all(operation.get("description") for operation in operations)
    known = set(served["components"]["schemas"])
    assert set(re.findall(r"#/components/schemas/([\w.-]+)", str(served))) <= known
    assert not [name for name in known if "__" in name or name.endswith(("-Input", "-Output"))], "two shapes share a name"
    assert served["components"]["schemas"]["Layout"]["properties"], "a layout is an object of anything"
    assert "HTTPValidationError" not in known, "a 422 is a problem, not FastAPI's own shape"
    assert main([str(tmp_path / "openapi.json")]) == 0
    assert (tmp_path / "openapi.json").stat().st_size > 10_000
    assert all(path.startswith("/api/") for path in served["paths"])
    assert not any(path.startswith("/api") for path in document(prefix=False)["paths"])


def test_the_frontend_s_client_is_made_from_this_document() -> None:
    """`ui/openapi.json` is a copy, so a change to a route or schema must pull it again: AGENTS.md has the command."""
    assert json.loads((ROOT / "ui" / "openapi.json").read_text()) == document(prefix=False, runner=True)


@pytest.mark.slow
def test_the_server_starts_worker_processes_cleanly(tmp_path: Path) -> None:
    """A real server, whose `__main__` each worker Trellis spawns imports again: it must solve there, and not serve."""
    with (tmp_path / "log.txt").open("w") as log:
        port = _free_port()
        server = subprocess.Popen(
            [sys.executable, "-m", "trellis_studio.api", "--port", str(port), "--state-dir", str(tmp_path / "state"), "--no-seed"], stdout=log, stderr=subprocess.STDOUT
        )
        try:
            _until_up(f"http://127.0.0.1:{port}/api/health", server)
            with httpx.Client(base_url=f"http://127.0.0.1:{port}/api") as client:
                everyone = client.get("/models/muni_ladder/portfolios", params={"limit": 300}).json()["items"]
                started = client.post("/runs", json={"model_id": "muni_ladder", "portfolios": [item["portfolio_id"] for item in everyone]}).json()
                end = time.monotonic() + 60
                while (run := client.get(f"/runs/{started['id']}").json())["status"] in {"Queued", "Running"} and time.monotonic() < end:
                    time.sleep(0.1)
            assert (run["status"], run["accepted_count"], run["message"]) == ("Completed", 300, "")
        finally:
            server.terminate()
            code = server.wait(20)
    text = (tmp_path / "log.txt").read_text()
    assert code in {0, -signal.SIGTERM}, text  # uvicorn closes down, then passes the signal on
    assert "Finished server process" in text
    assert "workers=4" in text, "the run used no worker processes"
    assert text.count("Uvicorn running") == 1, "a worker served too"
    assert "Traceback" not in text


def _free_port() -> int:
    with socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        return int(found.getsockname()[1])


def _until_up(url: str, server: subprocess.Popen[bytes]) -> None:
    for _ in range(300):
        assert server.poll() is None, "the server stopped"
        try:
            httpx.get(url, timeout=1).raise_for_status()
        except httpx.TransportError:
            time.sleep(0.1)
        else:
            return
    pytest.fail("the server did not start")
