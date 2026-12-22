"""Runs: launching, replaying and reading them, and telling a rule's rejection from the model's own error."""

import csv
import io
import json
from collections.abc import Callable
from typing import Any, Never

import pytest
from api_client import Api, copied, install, pointers
from helpers import MODELS, frames

from trellis_studio import registry

type RunOf = Callable[..., dict[str, Any]]


def first_portfolios(model_id: str, count: int) -> list[str]:
    return [str(portfolio) for portfolio in frames(model_id)["portfolios"]["portfolio_id"][:count]]


@pytest.mark.parametrize("model_id", MODELS)
def test_every_model_runs_and_is_read_back(api: Api, run_of: RunOf, model_id: str) -> None:
    run = run_of(model_id)
    spec = registry.view_spec(model_id)
    assert run["status"] == "Completed", run["message"] or run["top_rejection_reasons"]
    assert run["accepted_count"] == run["portfolio_count"] > 0
    assert (run["rejected_count"], run["fault_count"], run["top_rejection_reasons"]) == (0, 0, [])
    assert [kpi["key"] for kpi in run["kpis"]] == [kpi.key for kpi in spec.kpis]
    assert all(kpi["value"] is not None for kpi in run["kpis"])
    held = {kpi.key for kpi in spec.kpis if kpi.reference is not None}
    assert {kpi["key"] for kpi in run["kpis"] if kpi["reference_value"] is not None} == held
    for kpi in run["kpis"]:
        was = kpi["reference_comparison"] == "was"
        unjudged = kpi["reference_comparison"] == "equal" and kpi["good"] == "neutral"
        assert (kpi["reference_status"] is None) == (was or unjudged or kpi["reference_value"] is None), "what a number was is no limit on it"
        assert kpi["reference_delta"] == (pytest.approx(kpi["value"] - kpi["reference_value"]) if was else None)
    assert all(rule["pass_count"] + rule["warn_count"] + rule["fail_count"] == run["portfolio_count"] for rule in run["compliance_summary"])
    assert (run["plan"] is not None) == spec.uses_plan
    assert [dataset["name"] for dataset in run["available_datasets"]] == [dataset.name for dataset in spec.datasets]
    for dataset in run["available_datasets"]:
        assert api.table(f"/runs/{run['id']}/analysis/{dataset['name']}").num_rows == dataset["row_count"]
    page = api.get(f"/runs/{run['id']}/proposals", limit=5)
    assert page["total_count"] == page["filtered_count"] == run["proposal_count"]
    assert page["gross_face_usd"] == pytest.approx(run["gross_notional_usd"])
    assert {item["side"] for item in page["items"]} <= set(spec.blotter.allowed_sides)
    assert all(item["extra"].keys() == {extra.column for extra in spec.blotter.extra_columns} for item in page["items"])
    assert all(item["compliance"].keys() == {badge.rule_id for badge in spec.blotter.compliance_badges} for item in page["items"])


def test_a_run_in_a_list_carries_no_proposals(api: Api, run_of: RunOf) -> None:
    run = run_of("muni_tlh")
    page = api.get("/runs", model_id="muni_tlh", status="Completed")
    item = next(item for item in page["items"] if item["id"] == run["id"])
    assert item == {name: run[name] for name in item}, "the list and the page disagree"
    assert item["kpis"]
    assert item["preset_id"] == "default"
    assert not {"proposals", "compliance_summary", "plan"} & item.keys()
    assert page["filtered_count"] <= page["total_count"]
    assert [found["id"] for found in page["items"]] == sorted((found["id"] for found in page["items"]), reverse=True)
    assert api.get("/runs", 200, model_id="muni_tlh", status="Completed", limit=1, offset=1)["items"] == page["items"][1:2], "a page is not where the list says"
    api.get("/runs", 422, status="Done")


def test_a_run_of_some_portfolios_with_some_params(api: Api) -> None:
    run = api.run("taxable_cash", preset_id="carry", params={"max_issuer_pct": 0.04}, portfolios=first_portfolios("taxable_cash", 2), label="  Two clients  ")
    assert run["portfolio_count"] == 2
    assert run["requested_portfolios"] == first_portfolios("taxable_cash", 2)
    assert run["label"] == "Two clients"
    assert run["preset_id"] is None, "changed params are no preset's"
    carry = registry.find("taxable_cash").params("carry").model_dump(mode="json")
    assert run["params"] == carry | {"max_issuer_pct": 0.04}
    assert {item["portfolio_id"] for item in api.get(f"/runs/{run['id']}/portfolios")["items"]} == set(first_portfolios("taxable_cash", 2))


def test_a_replay_solves_the_saved_inputs_again(api: Api, run_of: RunOf) -> None:
    parent = run_of("taxable_rebalance")
    same = api.run("taxable_rebalance", replay_from_run_id=parent["id"])
    assert (same["parent_run_id"], same["preset_id"], same["as_of_date"]) == (parent["id"], "default", parent["as_of_date"])
    assert [kpi["value"] for kpi in same["kpis"]] == pytest.approx([kpi["value"] for kpi in parent["kpis"]])
    assert same["snapshot_id"] != parent["snapshot_id"]
    changed = api.run("taxable_rebalance", replay_from_run_id=parent["id"], params={"max_turnover_pct": 0.1})
    assert changed["params"] == parent["params"] | {"max_turnover_pct": 0.1}
    assert changed["kpis"] != parent["kpis"]
    again = api.run("taxable_rebalance", replay_from_run_id=changed["id"])
    assert again["params"] == changed["params"], "a replay of a replay lost its params"


def test_a_run_is_checked_before_it_is_queued(api: Api, run_of: RunOf) -> None:
    parent = run_of("taxable_cash")["id"]  # made here if no test has, so before the count
    before = api.get("/runs")["total_count"]
    base = {"model_id": "taxable_cash"}
    refused = {
        "a param out of range": ({"params": {"max_issuer_pct": 40.0}}, "#/params/max_issuer_pct"),
        "a param that is text": ({"params": {"max_issuer_pct": "0.05"}}, "#/params/max_issuer_pct"),
        "a misspelled param": ({"params": {"max_isuer_pct": 0.05}}, "#/params/max_isuer_pct"),
        "an unknown preset": ({"preset_id": "nope"}, "#/preset_id"),
        "an unknown portfolio": ({"portfolios": [*first_portfolios("taxable_cash", 1), "NOPE"]}, "#/portfolios/1"),
        "no portfolios": ({"portfolios": []}, "#/portfolios"),
        "another date": ({"as_of_date": "2001-01-01"}, "#/as_of_date"),
        "a misspelled key": ({"preset": "carry"}, "#/preset"),
    }
    for why, (body, pointer) in refused.items():
        assert pointers(api.post("/runs", base | body, 422)) == [pointer], why
    assert "Error" not in api.post("/runs", base | {"params": {"max_issuer_pct": 40.0}}, 422)["detail"]
    assert pointers(api.post("/runs", base | {"replay_from_run_id": parent, "portfolios": ["X"]}, 422)) == ["#/portfolios"]
    assert pointers(api.post("/runs", {"model_id": "muni_tlh", "replay_from_run_id": parent}, 422)) == ["#/replay_from_run_id"]
    api.post("/runs", base | {"replay_from_run_id": 999_999}, 404)
    assert api.get("/runs")["total_count"] == before, "a refused run was recorded"


def test_rejections_by_the_rules_are_not_faults(api: Api, run_of: RunOf) -> None:
    run = run_of("muni_tlh", "high_conviction")
    assert run["status"] == "Partial"
    assert run["rejected_count"] > 0
    assert run["fault_count"] == 0
    assert run["accepted_count"] + run["rejected_count"] == run["portfolio_count"]
    reasons = run["top_rejection_reasons"]
    assert reasons
    assert not any(reason["is_fault"] for reason in reasons)
    turned_down = api.get(f"/runs/{run['id']}/portfolios", status="rejected")
    assert turned_down["filtered_count"] == run["rejected_count"]
    assert all(item["reasons"] and not item["is_fault"] and item["proposal_count"] == 0 for item in turned_down["items"])
    assert api.get(f"/runs/{run['id']}/portfolios", status="fault")["items"] == []
    ordered = {item["portfolio_id"] for item in api.proposals(run["id"])}
    assert not ordered & {item["portfolio_id"] for item in turned_down["items"]}, "a rejected portfolio's trades are offered"


def _breaks(*_: object, **__: object) -> Never:
    raise KeyError("score")  # noqa: EM101 -- as a model's own code would


def test_a_model_s_own_error_is_a_fault_and_fails_the_run(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, copied("taxable_cash", "contoso_broken", solve=_breaks))
    run = api.run("contoso_broken")
    assert run["status"] == "Failed"
    assert run["message"]
    assert (run["accepted_count"], run["rejected_count"]) == (0, 0)
    assert run["fault_count"] == run["portfolio_count"]
    assert run["top_rejection_reasons"][0]["is_fault"]
    assert "KeyError" in run["top_rejection_reasons"][0]["example"]
    assert all(item["is_fault"] for item in api.get(f"/runs/{run['id']}/portfolios", status="fault")["items"])
    assert all(kpi["value"] is None and kpi["reference_status"] is None for kpi in run["kpis"])
    assert api.post("/orders/from-filter", {"run_id": run["id"]}, 409)["detail"]


def test_one_faulty_portfolio_leaves_the_rest_standing(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    solve = registry.find("taxable_cash").trellis.solve
    assert solve is not None
    broken = first_portfolios("taxable_cash", 1)[0]

    def sometimes(portfolio: Any, *rest: object, **named: object) -> object:  # noqa: ANN401 -- Trellis' own argument
        return _breaks() if portfolio.portfolio_id == broken else solve(portfolio, *rest, **named)

    install(monkeypatch, copied("taxable_cash", "contoso_shaky", solve=sometimes))
    run = api.run("contoso_shaky")
    assert (run["status"], run["fault_count"], run["rejected_count"]) == ("Partial", 1, 0)
    assert [item["portfolio_id"] for item in api.get(f"/runs/{run['id']}/portfolios", status="fault")["items"]] == [broken]


def test_a_run_that_cannot_load_fails_with_why(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, copied("taxable_cash", "contoso_unready", prepare_run=_breaks))
    run = api.run("contoso_unready")
    assert run["status"] == "Failed"
    assert "score" in run["message"]
    assert not run["has_results"]
    for path in ("proposals", "portfolios", "proposals.csv", "snapshot", "analysis/proposals"):
        answer = api.http.get(f"/api/runs/{run['id']}/{path}")
        assert answer.status_code == 409, path
    api.post("/sweeps", {"base_run_id": run["id"], "mode": "presets", "preset_ids": ["default"]}, 409)
    api.post("/runs", {"model_id": "contoso_unready", "replay_from_run_id": run["id"]}, 409)


def test_portfolios_are_sorted_by_field_or_metric(api: Api, run_of: RunOf) -> None:
    path = f"/runs/{run_of('muni_tlh')['id']}/portfolios"
    values = [item["metrics"]["tax_alpha_usd"] for item in api.get(path, sort="-tax_alpha_usd")["items"]]
    assert values == sorted(values, reverse=True)
    faces = [item["gross_face_usd"] for item in api.get(path, sort="gross_face_usd")["items"]]
    assert faces == sorted(faces)
    first = api.get(path, limit=1)["items"][0]["portfolio_id"]
    assert [item["portfolio_id"] for item in api.get(path, search=first.lower())["items"]] == [first]
    assert "sort" in {error["parameter"] for error in api.get(path, 422, sort="nope")["errors"]}


def test_proposals_are_filtered_sorted_and_totalled(api: Api, run_of: RunOf) -> None:
    run = run_of("taxable_rebalance")
    path = f"/runs/{run['id']}/proposals"
    everything = api.proposals(run["id"])
    assert len(everything) == run["proposal_count"]
    for side in ("Buy", "Sell"):
        page = api.get(path, side=side, limit=2)
        mine = [item for item in everything if item["side"] == side]
        assert page["filtered_count"] == len(mine)
        assert page["total_count"] == len(everything)
        assert page[f"{side.lower()}_face_usd"] == page["gross_face_usd"] == sum(item["face_usd"] for item in mine), "the totals are the page's and not the filter's"
        assert page["est_cost_usd"] == pytest.approx(sum(item["cost_usd"] for item in mine))
        assert page["est_net_usd"] == pytest.approx(sum(item["net_money_usd"] for item in mine) * (1 if side == "Sell" else -1))
    portfolio, issuer = everything[0]["portfolio_id"], everything[0]["issuer_name"]
    assert {item["portfolio_id"] for item in api.proposals(run["id"], portfolio_id=portfolio)} == {portfolio}
    assert {item["issuer_name"] for item in api.proposals(run["id"], search=issuer.upper())} == {issuer}
    paged = [item["proposal_id"] for offset in range(0, len(everything), 10) for item in api.get(path, sort="-face_usd", limit=10, offset=offset)["items"]]
    assert len(set(paged)) == len(everything), "pages overlap"
    faces = [item["face_usd"] for item in api.proposals(run["id"], sort="-face_usd")]
    assert faces == sorted(faces, reverse=True)
    api.get(path, 422, sort="__search")
    api.get(path, 422, side="Hold")


def test_the_csv_holds_what_the_filters_do(api: Api, run_of: RunOf) -> None:
    run = run_of("taxable_rebalance")
    answer = api.http.get(f"/api/runs/{run['id']}/proposals.csv", params={"side": "Sell", "sort": "-face_usd"})
    assert answer.headers["content-type"].startswith("text/csv")
    assert answer.headers["content-disposition"] == f'attachment; filename="{run["code"]}-taxable_rebalance-proposals.csv"'
    rows = list(csv.DictReader(io.StringIO(answer.text)))
    page = api.proposals(run["id"], side="Sell", sort="-face_usd")
    assert [(row["proposal_id"], int(row["face_usd"]), float(row["limit_price"])) for row in rows] == [
        (item["proposal_id"], item["face_usd"], item["limit_price"]) for item in page
    ]
    empty = api.http.get(f"/api/runs/{run['id']}/proposals.csv", params={"search": "no such bond"})
    assert len(empty.text.splitlines()) == 1, "an empty file still has its header"


def test_a_snapshot_downloads_as_one_file(api: Api, run_of: RunOf) -> None:
    run = run_of("ins_new_money")
    answer = api.http.get(f"/api/runs/{run['id']}/snapshot")
    assert answer.headers["content-disposition"] == f'attachment; filename="{run["code"]}-ins_new_money.json"'
    saved = json.loads(answer.text)
    assert saved["run"]["kpis"] == run["kpis"]
    assert saved["manifest"]["run_id"] == run["snapshot_id"]
    assert saved["results"]["proposals"]["row_count"] == run["proposal_count"]
    assert all(
        len(table["rows"]) == min(table["row_count"], 200) and table["truncated"] == (table["row_count"] > 200)
        for group in ("inputs", "results")
        for table in saved[group].values()
    )


def test_unknown_runs_and_datasets_are_404s(api: Api, run_of: RunOf) -> None:
    for path in ("", "/portfolios", "/proposals", "/snapshot", "/analysis/proposals", "/state-before/X"):
        api.get(f"/runs/999999{path}", 404)
    assert "nope" in api.get(f"/runs/{run_of('muni_tlh')['id']}/analysis/nope", 404)["detail"]
    api.get("/runs/abc", 422)


def test_runs_are_found_by_code_or_label(api: Api, run_of: RunOf) -> None:
    run = run_of("taxable_rebalance")
    named = {item["code"] for item in api.get("/runs", search=run["code"].lower())["items"]}
    assert run["code"] in named
    assert run["code"] in {item["code"] for item in api.get("/runs", search=run["label"].upper(), model_id="taxable_rebalance")["items"]}
    nothing = api.get("/runs", search="no run is called this")
    assert (nothing["items"], nothing["filtered_count"]) == ([], 0)
    assert nothing["total_count"] >= 1
