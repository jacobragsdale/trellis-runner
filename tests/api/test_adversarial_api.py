"""The API under callers nobody would want: many at once for one proposal, batches with one bad ticket at the end, and
requests made of the wrong things. A request may be refused, with a problem a user can read. None may be a server error,
and none may leave half of itself behind."""

import io
import json
import re
import sqlite3
import threading
from collections import Counter
from collections.abc import Callable, Generator, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pyarrow as pa
import pytest
from api_client import ARROW, Api, NewRuns, copied, install, pointers, ticket
from fastapi.testclient import TestClient
from helpers import MODELS, NOBODY

from trellis_studio import registry
from trellis_studio.api import catalog, create_app
from trellis_studio.api.runner import QUEUE_LIMIT

type RunOf = Callable[..., dict[str, Any]]

CROWD = 16
"""How many callers ask at once."""
PAST_SQLITE = (2**63, -(2**63) - 1, 10**30)
HOSTILE = ("' OR 1=1 --", "'; DROP TABLE orders; --", '" UNION SELECT * FROM runs --', "%", "_", "\\", "a\x00b", "../../etc/passwd", "\N{GRINNING FACE}")


@pytest.fixture(scope="module")
def state(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("adversarial")


@pytest.fixture(scope="module")
def desk(state: Path) -> Generator[Api]:
    """An app of its own, so what these tests count is theirs. A server error is an answer here, and not an exception."""
    with TestClient(create_app(state, seed=False), raise_server_exceptions=False) as client:
        yield Api(client)


@pytest.fixture(scope="module")
def new_run(desk: Api) -> NewRuns:
    return NewRuns(desk)


def at_once(calls: Sequence[Callable[[], httpx.Response]]) -> list[httpx.Response]:
    """Every call's answer, each made from a thread of its own, all let go together."""
    gate = threading.Barrier(len(calls))

    def go(call: Callable[[], httpx.Response]) -> httpx.Response:
        gate.wait(30)
        return call()

    with ThreadPoolExecutor(len(calls)) as pool:
        found = list(pool.map(go, calls))
    for answer in found:
        assert answer.status_code < 500, answer.text
        assert "locked" not in answer.text
    return found


def codes(answers: Sequence[httpx.Response]) -> dict[int, int]:
    return dict(Counter(answer.status_code for answer in answers))


def held(state: Path, statement: str, *values: object) -> list[tuple[Any, ...]]:
    """What the file on disk holds, read apart from the app."""
    connection = sqlite3.connect(f"file:{state / 'studio.db'}?mode=ro", uri=True)
    try:
        return connection.execute(statement, values).fetchall()
    finally:
        connection.close()


def orders_of(state: Path, run_id: int) -> tuple[int, int, int]:
    """A run's batches, orders and audited submissions, as the file holds them."""
    batches, orders, audited = (
        int(held(state, f"SELECT COUNT(*) FROM {table} WHERE run_id = ?{more}", run_id)[0][0])  # noqa: S608 -- the names are these
        for table, more in (("order_batches", ""), ("orders", ""), ("compliance_audit", " AND action = 'submitted'"))
    )
    return batches, orders, audited


# many at once


def test_one_proposal_goes_to_one_of_a_crowd(desk: Api, new_run: NewRuns, state: Path) -> None:
    run = new_run()
    for turn, one in enumerate(desk.proposals(run["id"])[:4], start=1):
        body = {"run_id": run["id"], "tickets": [ticket(one)]}
        answers = at_once([lambda key=f"{one['proposal_id']} {caller}", body=body: desk.http.post("/api/orders", json=body | {"idempotency_key": key}) for caller in range(CROWD)])
        assert codes(answers) == {201: 1, 409: CROWD - 1}
        for refused in (answer.json() for answer in answers if answer.status_code == 409):
            assert pointers(refused) == ["#/tickets/0/proposal_id"]
        assert orders_of(state, run["id"]) == (turn, turn, turn)


def test_one_key_makes_one_batch_however_often_it_is_sent(desk: Api, new_run: NewRuns, state: Path) -> None:
    run = new_run()
    tickets = [ticket(one) for one in desk.proposals(run["id"])[:6]]
    body = {"run_id": run["id"], "tickets": tickets, "idempotency_key": "one key"}
    answers = at_once([lambda: desk.http.post("/api/orders", json=body)] * CROWD)
    assert codes(answers) == {201: CROWD}
    found = [answer.json() for answer in answers]
    assert sum(not one["idempotent_replay"] for one in found) == 1
    assert len({(one["batch_id"], tuple(one["order_ids"])) for one in found}) == 1
    assert orders_of(state, run["id"]) == (1, len(tickets), len(tickets))


def test_one_key_for_different_tickets_is_refused(desk: Api, new_run: NewRuns, state: Path) -> None:
    run = new_run()
    tickets = [ticket(one) for one in desk.proposals(run["id"])[:CROWD]]
    answers = at_once([lambda one=one: desk.http.post("/api/orders", json={"run_id": run["id"], "tickets": [one], "idempotency_key": "for many"}) for one in tickets])
    assert codes(answers) == {201: 1, 409: len(tickets) - 1}
    assert all(pointers(answer.json()) == ["#/idempotency_key"] for answer in answers if answer.status_code == 409)
    assert orders_of(state, run["id"]) == (1, 1, 1)


def test_batches_that_overlap_are_placed_whole_or_not_at_all(desk: Api, new_run: NewRuns, state: Path) -> None:
    run = new_run()
    tickets = [ticket(one) for one in desk.proposals(run["id"])]
    middle = len(tickets) // 2
    batches = [tickets[: middle + 1], tickets[middle:]] * (CROWD // 2)
    answers = at_once([lambda batch=batch: desk.http.post("/api/orders", json={"run_id": run["id"], "tickets": batch}) for batch in batches])
    [placed] = [answer.json() for answer in answers if answer.status_code == 201]
    assert codes(answers) == {201: 1, 409: CROWD - 1}
    assert orders_of(state, run["id"]) == (1, placed["ticket_count"], placed["ticket_count"])


def test_everything_that_matches_is_ordered_once(desk: Api, new_run: NewRuns, state: Path) -> None:
    run = new_run()
    count = run["proposal_count"]
    desk.post("/orders/from-filter", {"run_id": run["id"], "expected_count": count - 1}, 409)
    assert orders_of(state, run["id"]) == (0, 0, 0), "a stale count ordered some of them"
    single = {"run_id": run["id"], "tickets": [ticket(desk.proposals(run["id"])[-1])]}
    whole = {"run_id": run["id"], "expected_count": count}
    answers = at_once([lambda: desk.http.post("/api/orders/from-filter", json=whole)] * (CROWD - 1) + [lambda: desk.http.post("/api/orders", json=single)])
    [placed] = [answer.json() for answer in answers if answer.status_code == 201]
    assert set(codes(answers)) <= {201, 409, 422}
    assert placed["ticket_count"] in {1, count}
    assert orders_of(state, run["id"]) == (1, placed["ticket_count"], placed["ticket_count"])


def test_an_order_is_cancelled_once_and_then_its_proposal_is_free(desk: Api, new_run: NewRuns, state: Path) -> None:
    run = new_run()
    body = {"run_id": run["id"], "tickets": [ticket(desk.proposals(run["id"])[0])]}
    for turn in range(1, 4):
        [order] = desk.post("/orders", body, 201)["order_ids"]
        answers = at_once([lambda order=order: desk.http.post(f"/api/orders/{order}/cancel")] * CROWD)
        assert codes(answers) == {200: 1, 409: CROWD - 1}
        assert held(state, "SELECT COUNT(*) FROM compliance_audit WHERE order_id = ? AND action = 'cancelled'", order) == [(1,)]
        assert orders_of(state, run["id"])[1] == turn
    assert desk.get("/orders", run_id=run["id"])["cancelled_count"] == 3


def test_cancels_that_overlap_are_whole_or_nothing(desk: Api, new_run: NewRuns) -> None:
    run = new_run()
    ids = desk.post("/orders/from-filter", {"run_id": run["id"]}, 201)["order_ids"]
    middle = len(ids) // 2
    parts = [ids[: middle + 1], ids[middle:]] * (CROWD // 2)
    answers = at_once([lambda part=part: desk.http.post("/api/orders/cancel-batch", json={"order_ids": part}) for part in parts])
    [done] = [answer.json() for answer in answers if answer.status_code == 200]
    assert codes(answers) == {200: 1, 409: CROWD - 1}
    assert desk.get("/orders", run_id=run["id"])["cancelled_count"] == done["cancelled_count"]


def test_orders_go_through_while_runs_solve(desk: Api, new_run: NewRuns) -> None:
    """Readers and writers of the records while the solver writes its own."""
    run = new_run()
    proposals = desk.proposals(run["id"])
    launched = [desk.post("/runs", {"model_id": "taxable_cash"}, 202)["id"] for _ in range(2)]

    def trade(one: dict[str, Any]) -> httpx.Response:
        placed = desk.http.post("/api/orders", json={"run_id": run["id"], "tickets": [ticket(one)]})
        assert placed.status_code == 201, placed.text
        cancelled = desk.http.post(f"/api/orders/{placed.json()['order_ids'][0]}/cancel")
        assert cancelled.status_code == 200, cancelled.text
        read = desk.http.get("/api/orders", params={"run_id": run["id"]})
        assert isinstance(read, httpx.Response)
        return read

    assert codes(at_once([lambda one=one: trade(one) for one in proposals[:CROWD]])) == {200: min(CROWD, len(proposals))}
    assert [desk.finished("/runs", one)["status"] for one in launched] == ["Completed"] * 2
    page = desk.get("/orders", run_id=run["id"])
    assert (page["active_count"], page["cancelled_count"]) == (0, min(CROWD, len(proposals)))


def test_a_crowd_of_launches_fills_the_queue_and_no_more(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gate, solve = threading.Event(), registry.find("taxable_cash").trellis.solve
    assert solve is not None

    def waits(*given: object, **named: object) -> object:
        gate.wait(60)
        return solve(*given, **named)

    install(monkeypatch, copied("taxable_cash", "contoso_slow", solve=waits))
    one = [catalog.Books().of(registry.find("taxable_cash")).ids[0]]
    with TestClient(create_app(tmp_path, seed=False), raise_server_exceptions=False) as client:
        api = Api(client)
        try:
            answers = at_once([lambda: client.post("/api/runs", json={"model_id": "contoso_slow", "portfolios": one})] * (QUEUE_LIMIT + 6))
            assert codes(answers) == {202: QUEUE_LIMIT, 429: 6}
            assert {answer.json()["type"] for answer in answers if answer.status_code == 429} == {"queue-full"}
        finally:
            gate.set()
        launched = [answer.json()["id"] for answer in answers if answer.status_code == 202]
        assert [api.finished("/runs", run_id)["status"] for run_id in launched] == ["Completed"] * QUEUE_LIMIT


# one bad ticket


@pytest.mark.parametrize(
    "bad",
    [
        ("side", {"side": "Sell"}, 422),
        ("face_usd", {"face_usd": 5_001}, 422),
        ("face_usd", {"face_usd": 100_000_000}, 422),
        ("limit_price", {"limit_price": 999.0}, 422),
        ("limit_price", {"limit_price": 0.0001}, 422),
        ("proposal_id", {"proposal_id": "NOPE"}, 422),
        ("proposal_id", {}, 409),
    ],
    ids=["wrong side", "broken lot", "over the proposal", "far over its price", "far under its price", "no such proposal", "already ordered"],
)
def test_the_last_of_25_tickets_refuses_them_all(desk: Api, new_run: NewRuns, state: Path, bad: tuple[str, dict[str, object], int]) -> None:
    field, changed, status = bad
    run = new_run("muni_ladder", 6)
    proposals = desk.proposals(run["id"])[:25]
    assert len(proposals) == 25
    before = 0
    if not changed:
        desk.post("/orders", {"run_id": run["id"], "tickets": [ticket(proposals[-1])]}, 201)
        before = 1
    tickets = [ticket(one, side="Buy") for one in proposals]
    body = {"run_id": run["id"], "tickets": [*tickets[:-1], tickets[-1] | changed], "idempotency_key": f"{run['id']} last of 25"}
    problem = desk.post("/orders", body, status)
    assert pointers(problem) == [f"#/tickets/24/{field}"]
    assert orders_of(state, run["id"]) == (before, before, before), "a refused batch left something behind"
    good = body | {"tickets": tickets[: 25 - before]}
    assert desk.post("/orders", good, 201)["ticket_count"] == 25 - before, "a refused batch used up its key"


# the wrong things


def _documented(api: Api) -> list[tuple[str, str, list[dict[str, Any]]]]:
    """Every method, path and parameters the API has, from its own document."""
    paths = api.http.get("/api/openapi.json").json()["paths"]
    return [(method.upper(), path, operation.get("parameters", [])) for path, operations in paths.items() for method, operation in operations.items()]


def _whole(parameter: dict[str, Any]) -> bool:
    schema = parameter["schema"]
    return "integer" in {schema.get("type"), *(one.get("type") for one in schema.get("anyOf", []))}


def _asked(path: str, parameters: list[dict[str, Any]], given: dict[str, object]) -> tuple[str, dict[str, object]]:
    """The path and query with `given` in place, and something harmless for the rest that must be there."""
    plain = {"model_id": "taxable_cash", "dataset": "proposals", "kind": "trades"}
    values = {one["name"]: given.get(one["name"], 1 if _whole(one) else plain.get(one["name"], "X")) for one in parameters if one["required"] or one["name"] in given}
    query: dict[str, object] = {one["name"]: values.pop(one["name"]) for one in parameters if one["in"] == "query" and one["name"] in values}
    return re.sub(r"{(\w+)}", lambda found: str(values[found[1]]), path), query


def test_no_number_is_too_large_for_a_route(desk: Api) -> None:
    tried = 0
    for method, path, parameters in _documented(desk):
        for one in filter(_whole, parameters):
            for number in PAST_SQLITE:
                where, query = _asked(path, parameters, {one["name"]: number})
                answer = desk.http.request(method, where, params=query, json={} if method == "POST" else None)
                assert answer.status_code == 422, (method, where, query, answer.text)
                assert one["name"] in {error.get("parameter") for error in answer.json()["errors"]}
                tried += 1
    assert tried > 50


def test_no_number_is_too_large_for_a_body(desk: Api) -> None:
    row = {"portfolio_id": "A", "proposal_id": "B", "face_usd": 5_000, "limit_price": 100}
    for number in PAST_SQLITE:
        for path, body in (
            ("/runs", {"model_id": "taxable_cash", "replay_from_run_id": number}),
            ("/sweeps", {"mode": "presets", "base_run_id": number}),
            ("/orders", {"run_id": number, "tickets": [row]}),
            ("/orders", {"run_id": 1, "tickets": [row | {"face_usd": number}]}),
            ("/orders/from-filter", {"run_id": number}),
            ("/orders/cancel-batch", {"order_ids": [1, number]}),
        ):
            desk.post(path, body, 422)


def test_text_is_only_ever_text(desk: Api, new_run: NewRuns, state: Path) -> None:
    run = new_run()
    desk.post("/orders/from-filter", {"run_id": run["id"]}, 201)
    tables = held(state, "SELECT name FROM sqlite_master ORDER BY name")
    for text in HOSTILE:
        for method, path, parameters in _documented(desk):
            for one in parameters:
                if method == "GET" and one["in"] == "query" and not _whole(one):
                    where, query = _asked(path, parameters, {one["name"]: text, "run_id": run["id"], "base_run_id": run["id"], "compare_run_id": run["id"]})
                    answer = desk.http.get(where, params=query)
                    assert answer.status_code < 500, (where, query, answer.text)
                    if one["name"] == "search" and answer.headers["content-type"] == "application/json":
                        found = answer.json()
                        found = found.get("trade_diffs", found)
                        assert found["filtered_count"] == 0, (where, text, "a search for a wildcard or a quote matched everything")
        labelled = desk.post("/runs", {"model_id": "taxable_cash", "label": text, "portfolios": ["CASH-01"]}, 202)
        assert desk.finished("/runs", labelled["id"])["label"] == text
        assert labelled["id"] in {item["id"] for item in desk.get("/runs", search=text)["items"]}
    assert held(state, "SELECT name FROM sqlite_master ORDER BY name") == tables


def test_a_search_ignores_the_case_of_any_letter(desk: Api) -> None:
    run = desk.run("taxable_cash", label="ÜBERTRAG Ärmel", portfolios=["CASH-01"])
    for text in ("übertrag", "ÄRMEL", f"ts-{run['id']:04d}"):
        assert run["id"] in {item["id"] for item in desk.get("/runs", search=text)["items"]}, text


@pytest.mark.parametrize("name", ["..%2f..%2fetc%2fpasswd", "%2e%2e%2f%2e%2e", "..%5c..%5cwindows", "%00", "%ff", "a" * 4_000, "proposals.parquet", "%2e%2e%2fproposals"])
def test_no_name_leaves_its_folder(desk: Api, new_run: NewRuns, name: str) -> None:
    run_id = new_run()["id"]
    for path in (f"/api/models/{name}", f"/api/models/{name}/portfolios", f"/api/runs/{run_id}/analysis/{name}", f"/api/runs/{run_id}/state-before/{name}"):
        answer = desk.http.get(path)
        assert answer.status_code in {400, 404}, (path, answer.text[:300])
        assert answer.headers["content-type"] == "application/problem+json"
        assert "root:" not in answer.text


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999", "9" * 400, "9" * 5_000])
def test_a_number_json_does_not_have_is_refused(desk: Api, new_run: NewRuns, number: str) -> None:
    run = new_run()
    one = json.dumps(ticket(desk.proposals(run["id"])[0], limit_price="here")).replace('"here"', number)
    for path, body in (
        ("/runs", f'{{"model_id": "taxable_cash", "params": {{"max_issuer_pct": {number}}}}}'),
        ("/runs", f'{{"model_id": "taxable_cash", "params": {{"min_lot_usd": {number}}}}}'),
        ("/models/taxable_cash/validate-params", f'{{"params": {{"max_issuer_pct": {number}}}}}'),
        ("/sweeps", f'{{"mode": "grid", "base_run_id": {run["id"]}, "param_name": "max_issuer_pct", "values": [0.05, {number}]}}'),
        ("/orders", f'{{"run_id": {run["id"]}, "tickets": [{one}]}}'),
    ):
        answer = desk.http.post(f"/api{path}", content=body, headers={"content-type": "application/json"})
        if path.endswith("validate-params") and answer.status_code == 200:
            assert answer.json()["valid"] is False
        else:
            assert answer.status_code in {400, 422}, (path, answer.text[:300])
            assert answer.headers["content-type"] == "application/problem+json"
    assert desk.get("/orders", run_id=run["id"])["items"] == []


@pytest.mark.parametrize("body", [b"", b"[", b"null", b"[]", b'"text"', b"\xff\xfe", b"[" * 100_000, b'{"model_id": "\\ud800"}', b'{"model_id": ["taxable_cash"]}'])
def test_a_body_of_another_shape_is_refused(desk: Api, body: bytes) -> None:
    for path in ("/runs", "/sweeps", "/orders", "/orders/from-filter", "/orders/cancel-batch"):
        answer = desk.http.post(f"/api{path}", content=body, headers={"content-type": "application/json"})
        assert answer.status_code in {400, 422}, (path, answer.text[:300])
        assert answer.headers["content-type"] == "application/problem+json"


@pytest.mark.parametrize("day", ["2026-02-30", "2026-13-01", "yesterday", "9999-12-31", "0001-01-01", "2026-10-17", "", 20261016, -1])
def test_a_day_with_no_data_is_refused(desk: Api, day: object) -> None:
    desk.post("/runs", {"model_id": "taxable_cash", "as_of_date": day}, 422)


def test_a_page_is_no_larger_than_it_may_be(desk: Api, new_run: NewRuns) -> None:
    run_id = new_run()["id"]
    for path in ("/runs", "/orders", "/sweeps", "/models/taxable_cash/portfolios", f"/runs/{run_id}/proposals", f"/runs/{run_id}/portfolios"):
        for wrong in ({"limit": -1}, {"limit": 0}, {"limit": 501}, {"offset": -1}, {"limit": "ten"}, {"limit": 1.5}):
            desk.get(path, 422, **wrong)
        assert desk.get(path, offset=2**53 - 1)["items"] == [], "a page past the end is empty"


def test_two_models_runs_do_not_compare(desk: Api, new_run: NewRuns) -> None:
    one, other = new_run()["id"], new_run("muni_liquidity")["id"]
    for path in ("/diffs", "/diffs/analysis"):
        assert "model" in desk.get(path, 422, base_run_id=one, compare_run_id=other, kind="trades")["detail"]


def test_a_sweep_has_no_point_past_its_last(desk: Api, new_run: NewRuns) -> None:
    sweep = desk.sweep(mode="grid", base_run_id=new_run()["id"], param_name="max_issuer_pct", values=[0.05, 0.1])
    for place in (2, 99, 2**53 - 1):
        desk.post(f"/sweeps/{sweep['id']}/promote/{place}", expect=404)
    for wrong in (-1, "first", 1.5):
        desk.post(f"/sweeps/{sweep['id']}/promote/{wrong}", expect=422)


def test_only_a_model_that_shares_something_has_a_state(desk: Api, new_run: NewRuns) -> None:
    desk.get(f"/runs/{new_run()['id']}/state-before/CASH-01", 400)
    shared = new_run("inst_allocator", 4)["id"]
    desk.get(f"/runs/{shared}/state-before/NOBODY", 404)
    assert desk.get(f"/runs/{shared}/state-before/PENSION")


def test_a_bug_answers_with_a_problem_and_not_its_traceback(desk: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    def breaks(*_: object, **__: object) -> None:
        message = "a secret of the server's"
        raise RuntimeError(message)

    monkeypatch.setattr(registry, "discover", breaks)
    answer = desk.http.get("/api/models")
    assert (answer.status_code, answer.headers["content-type"], answer.json()["type"]) == (500, "application/problem+json", "internal-error")
    assert "secret" not in answer.text


# every table


@pytest.mark.parametrize("model_id", MODELS)
def test_every_table_streams_whether_or_not_anyone_is_accepted(api: Api, run_of: RunOf, model_id: str) -> None:
    accepted = run_of(model_id)
    ids = [item["portfolio_id"] for item in api.get(f"/runs/{accepted['id']}/portfolios", limit=6)["items"]]
    nobody = api.run(model_id, params=NOBODY[model_id], portfolios=ids)
    assert (nobody["status"], nobody["accepted_count"], nobody["fault_count"]) == ("Rejected", 0, 0), nobody["top_rejection_reasons"]
    assert nobody["top_rejection_reasons"]
    names = [dataset.name for dataset in registry.view_spec(model_id).datasets]
    for name in names:
        schemas = []
        for run in (accepted, nobody):
            answer = api.http.get(f"/api/runs/{run['id']}/analysis/{name}")
            assert (answer.status_code, answer.headers["content-type"]) == (200, ARROW)
            assert int(answer.headers["content-length"]) == len(answer.content)
            table = pa.ipc.open_stream(io.BytesIO(answer.content)).read_all()
            table.validate(full=True)
            schemas.append(table.schema)
        assert schemas[0] == schemas[1], name
    assert api.get(f"/runs/{nobody['id']}/proposals")["items"] == []
    assert api.http.get(f"/api/runs/{nobody['id']}/proposals.csv").text.count("\n") == 1, "a header, and no row"
    api.post("/orders/from-filter", {"run_id": nobody["id"]}, 409)
    diff = api.get("/diffs", base_run_id=accepted["id"], compare_run_id=nobody["id"])
    assert diff["portfolio_transitions"]["newly_rejected"] == len(ids)
