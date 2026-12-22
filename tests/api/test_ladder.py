"""The thousand-portfolio book through the API, and what an empty app is seeded with."""

import csv
import io
import time

import pyarrow as pa
import pytest
from api_client import Api
from fastapi.testclient import TestClient
from helpers import MODELS

from trellis_studio import registry
from trellis_studio.api import create_app
from trellis_studio.api.seeding import wanted

pytestmark = pytest.mark.slow
LADDER = "muni_ladder"
CLIENTS = 1_000


@pytest.fixture(scope="module")
def book(seeded: Api) -> int:
    """The seeded run of the whole book, for reading."""
    run = seeded.get("/runs", model_id=LADDER)["items"][-1]
    assert run["preset_id"] == "default"
    return int(run["id"])


def test_a_new_app_opens_with_a_run_of_every_model_and_runs_to_compare(seeded: Api) -> None:
    entries = {entry["model_id"]: entry for entry in seeded.get("/models")}
    assert entries.keys() == set(MODELS)
    for model_id, entry in entries.items():
        assert entry["completed_run_count"] >= 1, model_id
        assert entry["latest_run"]["kpis"], model_id
    presets = {(run["model_id"], run["preset_id"]) for run in seeded.get("/runs", limit=500)["items"]}
    assert set(wanted()) <= presets
    assert {(LADDER, "high_quality"), ("inst_allocator", "pooled"), ("ins_new_money", "capital_light")} <= presets
    first = seeded.get("/runs", limit=500)["items"][-len(wanted()) :]
    assert {run["status"] for run in first} == {"Completed"}


def test_the_whole_book_is_one_run(seeded: Api, book: int) -> None:
    run = seeded.get(f"/runs/{book}")
    assert (run["portfolio_count"], run["accepted_count"], run["rejected_count"], run["fault_count"]) == (CLIENTS, CLIENTS, 0, 0)
    assert run["proposal_count"] > 8_000
    listed = seeded.http.get("/api/runs")
    assert len(listed.content) < 100_000, "a list of runs carries a run's rows"
    page = seeded.get(f"/runs/{book}/portfolios", limit=50, offset=950)
    assert page["filtered_count"] == CLIENTS
    assert len(page["items"]) == 50


def test_every_dataset_streams_as_arrow_with_its_formats(seeded: Api, book: int) -> None:
    datasets = seeded.get(f"/runs/{book}")["available_datasets"]
    assert {dataset["name"] for dataset in datasets} == set(registry.find(LADDER).summary.datasets)
    for dataset in datasets:
        path = f"/runs/{book}/analysis/{dataset['name']}"
        table = seeded.table(path)
        assert table.num_rows == dataset["row_count"]
        assert any((field.metadata or {}).get(b"basis.format") for field in table.schema), f"{dataset['name']} lost its formats"
        assert any(pa.types.is_dictionary(field.type) for field in table.schema), f"{dataset['name']} repeats its text"
        batches = list(pa.ipc.open_stream(io.BytesIO(seeded.http.get(f"/api{path}").content)))
        assert batches[0].num_rows == min(2_048, table.num_rows), "the first rows wait for the rest"
        assert max(batch.num_rows for batch in batches) <= 65_536


def test_proposals_are_paged_filtered_and_exported(seeded: Api, book: int) -> None:
    path = f"/runs/{book}/proposals"
    page = seeded.get(path, limit=500, offset=8_000)
    assert page["total_count"] == page["filtered_count"] == seeded.get(f"/runs/{book}")["proposal_count"]
    assert len(page["items"]) == page["total_count"] - 8_000
    one = seeded.get(path, portfolio_id="MUNI-0500")
    assert {item["portfolio_id"] for item in one["items"]} == {"MUNI-0500"}
    issuer = one["items"][0]["issuer_name"]
    found = seeded.get(path, search=issuer, limit=1)
    rows = list(csv.DictReader(io.StringIO(seeded.http.get(f"/api{path}.csv", params={"search": issuer}).text)))
    assert len(rows) == found["filtered_count"] > 1
    assert sum(int(row["face_usd"]) for row in rows) == found["gross_face_usd"]
    everything = seeded.http.get(f"/api{path}.csv").text
    assert len(everything.splitlines()) == page["total_count"] + 1


def test_the_api_answers_while_the_book_solves(seeded: Api) -> None:
    started = seeded.post("/runs", {"model_id": LADDER, "label": "Busy"}, 202)
    waits: list[float] = []
    busy = 0
    while (status := seeded.get(f"/runs/{started['id']}")["status"]) in {"Queued", "Running"}:
        start = time.perf_counter()
        health = seeded.get("/health")
        waits.append(time.perf_counter() - start)
        busy += health["active_jobs"]
        time.sleep(0.02)
    assert status == "Completed"
    assert busy > 5, "the book was never seen solving"
    assert sorted(waits)[len(waits) // 2] < 0.1, f"half the answers took over {sorted(waits)[len(waits) // 2]:.3f} s"
    assert max(waits) < 2


def test_a_whole_book_is_ordered_at_once(seeded: Api) -> None:
    run = seeded.run(LADDER, label="To order")
    tickets = [
        {name: item[name] for name in ("portfolio_id", "proposal_id", "face_usd", "limit_price")} for offset in (0, 500) for item in seeded.proposals(run["id"], offset=offset)
    ]
    batch = seeded.post("/orders", {"run_id": run["id"], "tickets": tickets}, 201)
    assert batch["ticket_count"] == len(batch["order_ids"]) == 1_000
    assert batch["gross_face_usd"] == sum(int(str(one["face_usd"])) for one in tickets)
    left = seeded.get(f"/runs/{run['id']}/proposals", order_state="unordered", limit=1)["filtered_count"]
    assert left == run["proposal_count"] - 1_000
    seeded.post("/orders/from-filter", {"run_id": run["id"], "expected_count": left - 1}, 409)
    rest = seeded.post("/orders/from-filter", {"run_id": run["id"], "expected_count": left, "idempotency_key": "the-rest"}, 201)
    assert rest["ticket_count"] == left
    assert seeded.get(f"/runs/{run['id']}")["active_order_count"] == run["proposal_count"]
    totals = seeded.get("/orders", run_id=run["id"], limit=1)
    assert totals["active_count"] == run["proposal_count"]
    assert totals["active_gross_face_usd"] == run["gross_notional_usd"]
    again = seeded.post("/orders/from-filter", {"run_id": run["id"], "expected_count": left, "idempotency_key": "the-rest"}, 201)
    assert again["idempotent_replay"]
    assert again["order_ids"] == rest["order_ids"]
    assert seeded.post("/orders/cancel-batch", {"order_ids": rest["order_ids"]})["cancelled_count"] == left


def test_a_restart_keeps_the_runs_and_seeds_nothing_twice(seeded: Api, seeded_dir: object) -> None:
    before = seeded.get("/runs")["total_count"]
    start = time.perf_counter()
    with TestClient(create_app(seeded_dir)) as client:  # ty: ignore[invalid-argument-type]
        assert Api(client).get("/runs")["total_count"] == before
    assert time.perf_counter() - start < 5
