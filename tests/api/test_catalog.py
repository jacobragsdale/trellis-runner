"""The catalogue: every model's views and portfolios, and the check of its params."""

import json
from pathlib import Path

import pytest
from api_client import Api, copied, install
from helpers import MODELS, spec_of

from trellis_studio import registry
from trellis_studio.api.seeding import wanted


def test_health_says_what_is_running(api: Api) -> None:
    health = api.get("/health")
    assert health["status"] == "ok"
    assert health["model_count"] == len(MODELS)
    assert health["trellis_version"]
    assert {"active_jobs", "queued_jobs"} <= health.keys()


def test_every_model_is_listed_in_the_registry_s_order(api: Api) -> None:
    entries = api.get("/models")
    assert [entry["model_id"] for entry in entries] == list(registry.model_ids())
    assert all(entry["completed_run_count"] <= entry["run_count"] for entry in entries)


@pytest.mark.parametrize("model_id", MODELS)
def test_a_model_s_page_has_its_whole_spec(api: Api, model_id: str) -> None:
    detail = api.get(f"/models/{model_id}")
    assert detail["view_spec"] == spec_of(model_id).model_dump(mode="json"), "the spec changed on its way out"
    assert type(spec_of(model_id)).model_validate(detail["view_spec"]) == spec_of(model_id), "the spec cannot be read back"
    assert detail["trellis_schema"] == json.loads(json.dumps(registry.describe(model_id)))
    assert [preset["id"] for preset in detail["presets"]] == [preset.id for preset in registry.presets(model_id)]
    assert detail["summary"]["model_id"] == model_id
    assert detail["portfolio_count"] >= len(detail["sample_portfolios"]) > 0


@pytest.mark.parametrize("model_id", MODELS)
def test_params_are_checked_as_strictly_as_trellis_does(api: Api, model_id: str) -> None:
    path = f"/models/{model_id}/validate-params"
    defaults = api.post(path, {})
    assert defaults["valid"]
    assert defaults["normalized_params"] == registry.find(model_id).params().model_dump(mode="json")
    for preset in registry.presets(model_id):
        assert api.post(path, {"params": dict(preset.params)}) == api.post(path, {"preset_id": preset.id}), preset.id
    name = next(name for name, value in defaults["normalized_params"].items() if isinstance(value, float))
    for params, field in (({"no_such_param": 1}, "no_such_param"), ({name: "0.05"}, name), ({name: 1e12}, name)):
        verdict = api.post(path, {"params": params})
        assert not verdict["valid"]
        assert verdict["normalized_params"] is None
        assert [error["field"] for error in verdict["field_errors"]] == [field], verdict


def test_a_malformed_check_of_params_is_refused(api: Api) -> None:
    assert api.post("/models/muni_tlh/validate-params", {"params": [1]}, 422)["errors"][0]["pointer"] == "#/params"
    assert api.post("/models/muni_tlh/validate-params", {"param": {}}, 422)["errors"][0]["pointer"] == "#/param"
    assert "no preset" in api.post("/models/muni_tlh/validate-params", {"preset_id": "nope"}, 422)["detail"]


def test_an_unknown_model_is_a_404_everywhere(api: Api) -> None:
    for path in ("/models/nope", "/models/nope/portfolios"):
        assert "nope" in api.get(path, 404)["detail"]
    api.post("/models/nope/validate-params", {}, 404)
    api.post("/runs", {"model_id": "nope"}, 404)


def test_portfolios_are_searched_and_paged(api: Api) -> None:
    everyone = api.get("/models/muni_ladder/portfolios", limit=3, offset=2)
    assert (everyone["total_count"], everyone["filtered_count"]) == (1_000, 1_000)
    assert [item["portfolio_id"] for item in everyone["items"]] == ["MUNI-0003", "MUNI-0004", "MUNI-0005"]
    one = api.get("/models/muni_ladder/portfolios", search="muni-0777")
    assert [item["portfolio_id"] for item in one["items"]] == ["MUNI-0777"]
    assert one["items"][0]["attributes"], "the listing's own columns are missing"
    state = next(value for value in one["items"][0]["attributes"].values() if isinstance(value, str))
    found = api.get("/models/muni_ladder/portfolios", search=state)
    assert 0 < found["filtered_count"] <= 1_000, "an attribute cannot be searched"
    assert api.get("/models/muni_ladder/portfolios", search="no such client")["items"] == []
    api.get("/models/muni_ladder/portfolios", 422, limit=0)


def test_a_model_without_data_is_listed_and_not_run(api: Api, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    install(monkeypatch, copied("taxable_cash", "contoso_bare", directory=tmp_path))
    assert "contoso_bare" in [entry["model_id"] for entry in api.get("/models")]
    assert "no data" in api.get("/models/contoso_bare", 409)["detail"]
    api.post("/runs", {"model_id": "contoso_bare"}, 409)
    assert "contoso_bare" not in {model_id for model_id, _ in wanted()}, "an app with this model would not start"


def test_a_new_model_works_everywhere_untouched(api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    install(monkeypatch, copied("taxable_cash", "contoso_new"))
    assert api.get("/health")["model_count"] == len(MODELS) + 1
    assert "contoso_new" in [entry["model_id"] for entry in api.get("/models")]
    base, other = api.run("contoso_new"), api.run("contoso_new", preset_id="carry")
    assert base["status"] == "Completed"
    for dataset in base["available_datasets"]:
        assert api.table(f"/runs/{base['id']}/analysis/{dataset['name']}").num_rows == dataset["row_count"]
    assert api.sweep(base_run_id=base["id"], mode="presets", preset_ids=["default", "carry"])["status"] == "Completed"
    assert api.get("/diffs", base_run_id=base["id"], compare_run_id=other["id"])["param_diffs"]
    assert api.post("/orders/from-filter", {"run_id": base["id"]}, 201)["ticket_count"] == base["proposal_count"]
