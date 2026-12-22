"""Paper orders: each of a model's guardrails, and that a batch is all recorded or not at all."""

import json
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from api_client import Api, copied, install, pointers, ticket
from fastapi.testclient import TestClient
from helpers import frames

from trellis_studio import registry
from trellis_studio.api import create_app

type NewRun = Callable[..., dict[str, Any]]


@pytest.fixture(scope="module")
def state(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("orders")


@pytest.fixture(scope="module")
def api(state: Path) -> Any:  # noqa: ANN401 -- a generator of Api
    """An app of its own, so what these tests count is theirs."""
    with TestClient(create_app(state, seed=False)) as client:
        yield Api(client)


@pytest.fixture(scope="module")
def new_run(api: Api) -> NewRun:
    """A run no other test orders from, of two portfolios: the first is solved, and the rest replay it."""
    first: dict[str, int] = {}

    def make(model_id: str = "taxable_cash") -> dict[str, Any]:
        two = [str(portfolio) for portfolio in frames(model_id)["portfolios"]["portfolio_id"][:2]]
        run = api.run(model_id, **({"replay_from_run_id": first[model_id]} if model_id in first else {"portfolios": two}))
        first.setdefault(model_id, run["id"])
        return run

    return make


def audited(state: Path, run_id: int) -> list[tuple[str, str, list[dict[str, Any]]]]:
    connection = sqlite3.connect(state / "studio.db")
    try:
        rows = connection.execute("SELECT action, proposal_id, checks FROM compliance_audit WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()
    finally:
        connection.close()
    return [(action, proposal, json.loads(checks)) for action, proposal, checks in rows]


def test_an_order_is_recorded_and_shown_on_its_proposal(api: Api, new_run: NewRun, state: Path) -> None:
    run = new_run()
    one = api.proposals(run["id"])[0]
    batch = api.post("/orders", {"run_id": run["id"], "tickets": [ticket(one)]}, 201)
    assert (batch["ticket_count"], batch["gross_face_usd"], batch["idempotent_replay"]) == (1, one["face_usd"], False)
    assert batch["est_net_usd"] == pytest.approx(-one["net_money_usd"], abs=0.01), "a purchase costs its proposal's money"
    after = api.proposals(run["id"], portfolio_id=one["portfolio_id"])[0]
    assert (after["active_order_id"], after["ordered_face_usd"], after["order_status"]) == (batch["order_ids"][0], one["face_usd"], "Active")
    assert api.get(f"/runs/{run['id']}")["active_order_count"] == 1
    assert [item["proposal_id"] for item in api.proposals(run["id"], order_state="ordered")] == [one["proposal_id"]]
    assert len(api.proposals(run["id"], order_state="unordered")) == run["proposal_count"] - 1
    order = api.get("/orders", run_id=run["id"])["items"][0]
    assert (order["run_code"], order["model_id"], order["limit_price"], order["status"]) == (run["code"], "taxable_cash", one["limit_price"], "Active")
    action, proposal, checks = audited(state, run["id"])[0]
    assert (action, proposal) == ("submitted", one["proposal_id"])
    assert {check["rule"] for check in checks} == {"side", "lot", "least", "proposed", "price"}
    assert all(check["passed"] for check in checks)


@pytest.mark.parametrize("model_id", ["muni_liquidity", "taxable_cash", "taxable_rebalance", "inst_ldi"])
def test_every_proposal_can_be_ordered_as_it_is(api: Api, new_run: NewRun, model_id: str) -> None:
    run = new_run(model_id)
    proposals = api.proposals(run["id"])
    batch = api.post("/orders", {"run_id": run["id"], "tickets": [ticket(one, side=one["side"]) for one in proposals]}, 201)
    assert batch["ticket_count"] == run["proposal_count"]
    signed = sum(one["net_money_usd"] * (1 if one["side"] == "Sell" else -1) for one in proposals)
    assert batch["est_net_usd"] == pytest.approx(signed, abs=0.01 * len(proposals))


@pytest.mark.parametrize(("model_id", "wrong"), [("taxable_cash", "Sell"), ("muni_liquidity", "Buy")])
def test_the_wrong_side_is_refused(api: Api, new_run: NewRun, model_id: str, wrong: str) -> None:
    run = new_run(model_id)
    assert registry.view_spec(model_id).blotter.allowed_sides != (wrong,)
    problem = api.post("/orders", {"run_id": run["id"], "tickets": [ticket(api.proposals(run["id"])[0], side=wrong)]}, 422)
    assert pointers(problem) == ["#/tickets/0/side"]


def test_each_guardrail_refuses_at_its_edge(api: Api, new_run: NewRun, state: Path) -> None:
    run = new_run()
    rails = registry.view_spec("taxable_cash").blotter
    one = max(api.proposals(run["id"]), key=lambda item: item["face_usd"])
    price, tolerance = Decimal(str(one["limit_price"])), Decimal(str(rails.price_tolerance_pts))
    refused = {
        "a broken lot": ({"face_usd": one["face_usd"] - 1}, "face_usd", 1),
        "half a lot": ({"face_usd": one["face_usd"] - rails.lot_increment_usd // 2}, "face_usd", 1),
        "more than proposed": ({"face_usd": one["face_usd"] + rails.lot_increment_usd}, "face_usd", 1),
        "a tick over": ({"limit_price": float(price + tolerance + Decimal("0.0001"))}, "limit_price", 1),
        "a tick under": ({"limit_price": float(price - tolerance - Decimal("0.0001"))}, "limit_price", 1),
        "half a tick": ({"limit_price": float(price) + 0.00005}, "limit_price", 1),
        "nothing": ({"face_usd": 0}, "face_usd", 1),
        "part of a dollar": ({"face_usd": 5_000.5}, "face_usd", 1),
        "no such proposal": ({"proposal_id": "NOPE"}, "proposal_id", 1),
        "another portfolio's proposal": ({"portfolio_id": "NOPE"}, "proposal_id", 1),
    }
    for why, (changed, field, count) in refused.items():
        problem = api.post("/orders", {"run_id": run["id"], "tickets": [ticket(one, **changed)]}, 422)
        assert pointers(problem) == [f"#/tickets/0/{field}"] * count, why
    assert api.get("/orders", run_id=run["id"])["items"] == []
    turned_down = [(proposal, [check["rule"] for check in checks if not check["passed"]]) for action, proposal, checks in audited(state, run["id"]) if action == "refused"]
    assert turned_down == [(one["proposal_id"], [rule]) for rule in ("lot", "lot", "proposed", "price", "price")], "a refusal by a guardrail goes unaudited"
    for limit in (price + tolerance, price - tolerance):
        batch = api.post("/orders", {"run_id": run["id"], "tickets": [ticket(one, limit_price=float(limit))]}, 201)
        api.post(f"/orders/{batch['order_ids'][0]}/cancel")
    least = api.post("/orders", {"run_id": run["id"], "tickets": [ticket(one, face_usd=rails.min_trade_usd)]}, 201)
    assert least["gross_face_usd"] == rails.min_trade_usd


def test_part_of_a_proposal_costs_its_share(api: Api, new_run: NewRun) -> None:
    run = new_run()
    one = max(api.proposals(run["id"]), key=lambda item: item["face_usd"])
    face = one["face_usd"] - registry.view_spec("taxable_cash").blotter.lot_increment_usd
    batch = api.post("/orders", {"run_id": run["id"], "tickets": [ticket(one, face_usd=face, limit_price=round(one["limit_price"] - 0.1, 4))]}, 201)
    accrued = one["net_money_usd"] - one["face_usd"] * one["limit_price"] / 100
    expected = face * (one["limit_price"] - 0.1) / 100 + accrued * face / one["face_usd"]
    assert batch["est_net_usd"] == pytest.approx(-expected, abs=0.02)


def test_one_bad_ticket_of_five_records_none(api: Api, new_run: NewRun, state: Path) -> None:
    run = new_run()
    five = [ticket(one) for one in api.proposals(run["id"])[:5]]
    bad = [*five[:3], five[3] | {"face_usd": int(str(five[3]["face_usd"])) + 1}, five[4]]
    problem = api.post("/orders", {"run_id": run["id"], "tickets": bad, "idempotency_key": "five"}, 422)
    assert pointers(problem) == ["#/tickets/3/face_usd"] * 2, "over the proposal, and a broken lot"
    assert api.get("/orders", run_id=run["id"])["items"] == []
    assert api.get(f"/runs/{run['id']}")["active_order_count"] == 0
    assert "submitted" not in {action for action, _, _ in audited(state, run["id"])}
    batch = api.post("/orders", {"run_id": run["id"], "tickets": five, "idempotency_key": "five"}, 201)
    assert batch["ticket_count"] == 5, "a refused batch used up its key"


def test_a_proposal_has_one_active_order(api: Api, new_run: NewRun) -> None:
    run = new_run()
    first, second = (ticket(one) for one in api.proposals(run["id"])[:2])
    api.post("/orders", {"run_id": run["id"], "tickets": [first]}, 201)
    problem = api.post("/orders", {"run_id": run["id"], "tickets": [second, first]}, 409)
    assert pointers(problem) == ["#/tickets/1/proposal_id"]
    assert len(api.get("/orders", run_id=run["id"])["items"]) == 1, "the other ticket was recorded"
    assert pointers(api.post("/orders", {"run_id": run["id"], "tickets": [second, second]}, 422)) == ["#/tickets/1/proposal_id"]


def test_an_idempotency_key_makes_one_batch(api: Api, new_run: NewRun) -> None:
    run = new_run()
    first, second = (ticket(one) for one in api.proposals(run["id"])[:2])
    body = {"run_id": run["id"], "tickets": [first], "idempotency_key": "once"}
    batch = api.post("/orders", body, 201)
    again = api.post("/orders", body, 201)
    assert again == batch | {"idempotent_replay": True}
    assert len(api.get("/orders", run_id=run["id"])["items"]) == 1
    api.post(f"/orders/{batch['order_ids'][0]}/cancel")
    assert api.post("/orders", body, 201)["idempotent_replay"], "a retry after a cancel placed the order again"
    assert pointers(api.post("/orders", body | {"tickets": [second]}, 409)) == ["#/idempotency_key"]


def test_the_same_batch_sent_at_once_is_placed_once(api: Api, new_run: NewRun) -> None:
    run = new_run()
    tickets = [ticket(one) for one in api.proposals(run["id"])[:5]]
    with ThreadPoolExecutor(8) as pool:
        keyed = list(pool.map(lambda _: api.http.post("/api/orders", json={"run_id": run["id"], "tickets": tickets, "idempotency_key": "race"}), range(8)))
        bare = list(pool.map(lambda _: api.http.post("/api/orders", json={"run_id": run["id"], "tickets": tickets}), range(4)))
    assert [answer.status_code for answer in keyed] == [201] * 8
    assert len({answer.json()["batch_id"] for answer in keyed}) == 1
    assert sum(not answer.json()["idempotent_replay"] for answer in keyed) == 1
    assert [answer.status_code for answer in bare] == [409] * 4
    assert len(api.get("/orders", run_id=run["id"])["items"]) == 5


def test_a_cancelled_order_frees_its_proposal(api: Api, new_run: NewRun, state: Path) -> None:
    run = new_run()
    one = api.proposals(run["id"])[0]
    body = {"run_id": run["id"], "tickets": [ticket(one)]}
    first = api.post("/orders", body, 201)["order_ids"][0]
    assert api.post(f"/orders/{first}/cancel") == {"order_ids": [first], "cancelled_count": 1}
    freed = api.proposals(run["id"])[0]
    assert (freed["active_order_id"], freed["ordered_face_usd"], freed["order_status"]) == (None, None, "Cancelled")
    assert "already cancelled" in api.post(f"/orders/{first}/cancel", expect=409)["detail"]
    second = api.post("/orders", body, 201)["order_ids"][0]
    assert api.proposals(run["id"])[0]["active_order_id"] == second != first
    api.post("/orders/999999/cancel", expect=404)
    assert [action for action, _, _ in audited(state, run["id"])] == ["submitted", "cancelled", "submitted"]


def test_a_batch_cancel_is_all_or_none(api: Api, new_run: NewRun) -> None:
    run = new_run()
    ids = api.post("/orders/from-filter", {"run_id": run["id"]}, 201)["order_ids"]
    api.post(f"/orders/{ids[-1]}/cancel")
    api.post("/orders/cancel-batch", {"order_ids": ids}, 409)
    api.post("/orders/cancel-batch", {"order_ids": [ids[0], 999_999]}, 404)
    page = api.get("/orders", run_id=run["id"], limit=1)
    assert (page["active_count"], page["cancelled_count"]) == (len(ids) - 1, 1), "part of a refused cancel stood"
    assert api.post("/orders/cancel-batch", {"order_ids": ids[:-1]})["cancelled_count"] == len(ids) - 1


def test_a_filter_orders_what_it_shows(api: Api, new_run: NewRun) -> None:
    run = new_run("taxable_rebalance")
    sells = api.proposals(run["id"], side="Sell")
    api.post("/orders", {"run_id": run["id"], "tickets": [ticket(sells[0])]}, 201)
    body = {"run_id": run["id"], "side": "Sell"}
    api.post("/orders/from-filter", body | {"expected_count": len(sells)}, 409)
    batch = api.post("/orders/from-filter", body | {"expected_count": len(sells) - 1}, 201)
    assert batch["ticket_count"] == len(sells) - 1
    assert batch["est_net_usd"] == pytest.approx(sum(one["net_money_usd"] for one in sells[1:]), abs=0.01 * len(sells)), "sales raise cash"
    api.post("/orders/from-filter", body, 422)
    assert api.proposals(run["id"], order_state="ordered", side="Buy") == []
    orders = api.get("/orders", run_id=run["id"], side="Sell", limit=2)
    assert (orders["filtered_count"], len(orders["items"])) == (len(sells), 2)
    assert orders["active_gross_face_usd"] == sum(one["face_usd"] for one in sells)
    assert orders["active_est_net_usd"] == pytest.approx(sum(one["net_money_usd"] for one in sells), abs=0.01 * len(sells))
    assert api.get("/orders", run_id=run["id"], search=sells[0]["bond_id"].lower())["filtered_count"] >= 1
    assert api.get("/orders", run_id=run["id"], status="Cancelled")["active_count"] == len(sells), "the totals follow the tab"
    assert api.get("/orders", model_id="taxable_rebalance", run_id=run["id"])["filtered_count"] == len(sells)
    assert api.get("/orders", model_id="inst_ldi", run_id=run["id"])["items"] == []


def test_a_batch_has_a_size_and_a_run(api: Api, new_run: NewRun) -> None:
    run = new_run()
    one = ticket(api.proposals(run["id"])[0])
    assert pointers(api.post("/orders", {"run_id": run["id"], "tickets": []}, 422)) == ["#/tickets"]
    assert pointers(api.post("/orders", {"run_id": run["id"], "tickets": [one] * 1_001}, 422)) == ["#/tickets"]
    api.post("/orders", {"run_id": 999_999, "tickets": [one]}, 404)


def test_a_run_that_accepted_nobody_supplies_no_orders(api: Api) -> None:
    everyone = api.run("muni_tlh", preset_id="high_conviction")
    turned_down = [item["portfolio_id"] for item in api.get(f"/runs/{everyone['id']}/portfolios", status="rejected")["items"]]
    run = api.run("muni_tlh", preset_id="high_conviction", portfolios=turned_down)
    assert (run["status"], run["accepted_count"], run["fault_count"]) == ("Rejected", 0, 0)
    assert "rejected" in api.post("/orders/from-filter", {"run_id": run["id"]}, 409)["detail"]
    assert api.proposals(run["id"]) == []


def test_a_model_that_breaks_its_own_guardrails_orders_nothing(api: Api, state: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    model = registry.find("taxable_cash")
    strict = model.spec.model_copy(update={"blotter": model.spec.blotter.model_copy(update={"lot_increment_usd": 1_000_000_000})})
    module = SimpleNamespace(__name__=model.module.__name__, describe_views=lambda: strict, build_analysis_datasets=model.module.build_analysis_datasets)
    install(monkeypatch, replace(copied("taxable_cash", "contoso_strict"), module=module))
    run = api.run("contoso_strict")
    problem = api.post("/orders/from-filter", {"run_id": run["id"]}, 422)
    assert len(problem["errors"]) == run["proposal_count"]
    assert api.get("/orders", run_id=run["id"])["items"] == []
    assert [action for action, _, _ in audited(state, run["id"])] == ["refused"] * run["proposal_count"]
