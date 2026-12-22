"""Sweeps of a param and of presets, the frontier they find, and a point made a run."""

from collections.abc import Callable
from typing import Any

import pytest
from api_client import Api, pointers

from trellis_studio import registry

type RunOf = Callable[..., dict[str, Any]]


def beaten(one: dict[str, Any], points: list[dict[str, Any]], frontier: str) -> bool:
    """Whether another point is as good on both axes and better on one, worked out the long way."""
    x, y = (-1 if frontier.startswith("min_x") else 1), (-1 if frontier.endswith("min_y") else 1)
    better = [((other["x_value"] - one["x_value"]) * x, (other["y_value"] - one["y_value"]) * y) for other in points if other["x_value"] is not None]
    return any(dx >= 0 and dy >= 0 and (dx > 0 or dy > 0) for dx, dy in better)


@pytest.fixture(scope="module")
def grid(api: Api, run_of: RunOf) -> dict[str, Any]:
    return api.sweep(base_run_id=run_of("taxable_rebalance")["id"], mode="grid", param_name="max_turnover_pct", values=[0.05, 0.1, 0.2, 0.3])


def test_a_grid_sweep_finds_the_frontier(grid: dict[str, Any]) -> None:
    spec = registry.view_spec("taxable_rebalance").sweep
    assert grid["status"] == "Completed"
    assert grid["param_label"]
    assert [point["label"] for point in grid["points"]] == ["5%", "10%", "20%", "30%"]
    assert [point["param_value"] for point in grid["points"]] == [0.05, 0.1, 0.2, 0.3]
    assert [point["params"]["max_turnover_pct"] for point in grid["points"]] == [0.05, 0.1, 0.2, 0.3]
    assert (grid["x_axis"]["metric"], grid["y_axis"]["metric"], grid["frontier"]) == (spec.x.metric, spec.y.metric, spec.frontier)
    for point in grid["points"]:
        assert point["accepted_count"] + point["rejected_count"] + point["fault_count"] == 8
        assert point["table_values"].keys() == {axis.metric for axis in spec.table_metrics}
        assert point["seconds"] > 0
        assert point["is_frontier"] != beaten(point, grid["points"], grid["frontier"])
    turnover = [point["x_value"] for point in grid["points"]]
    assert turnover == sorted(turnover), "a looser cap turns over less"


def test_a_point_is_what_a_run_of_its_params_gives(run_of: RunOf, grid: dict[str, Any]) -> None:
    base = run_of("taxable_rebalance")
    same = next(point for point in grid["points"] if point["params"] == base["params"])
    kpis = {kpi["key"]: kpi["value"] for kpi in base["kpis"]}
    assert same["x_value"] == pytest.approx(kpis["turnover_pct"])
    assert same["preset_id"] == "default"


def test_a_point_is_promoted_to_a_run_that_can_be_ordered_from(api: Api, grid: dict[str, Any]) -> None:
    point = grid["points"][0]
    receipt = api.post(f"/sweeps/{grid['id']}/promote/0", expect=202)
    run = api.finished("/runs", receipt["id"])
    assert run["params"] == point["params"]
    assert (run["parent_run_id"], run["sweep_id"], run["variant_index"]) == (grid["base_run_id"], grid["id"], 0)
    assert run["label"] == f"{grid['param_label']} {point['label']}"
    assert next(kpi["value"] for kpi in run["kpis"] if kpi["key"] == "turnover_pct") == pytest.approx(point["x_value"])
    assert api.get(f"/sweeps/{grid['id']}")["points"][0]["promoted_run_id"] == run["id"]
    assert api.post("/orders/from-filter", {"run_id": run["id"]}, 201)["ticket_count"] == run["proposal_count"]
    api.post(f"/sweeps/{grid['id']}/promote/4", expect=404)
    api.post("/sweeps/999999/promote/0", expect=404)


def test_a_sweep_of_presets(api: Api, run_of: RunOf) -> None:
    base = run_of("taxable_liquidation")
    ids = [preset.id for preset in registry.presets("taxable_liquidation")]
    sweep = api.sweep(base_run_id=base["id"], mode="presets", preset_ids=ids)
    assert [point["preset_id"] for point in sweep["points"]] == ids
    assert all(point["param_value"] is None for point in sweep["points"])
    assert [point["label"] for point in sweep["points"]] == [preset.label for preset in registry.presets("taxable_liquidation")]
    assert sum(point["rejected_count"] for point in sweep["points"]) > 0, "a preset that expects rejections had none"
    assert sum(point["fault_count"] for point in sweep["points"]) == 0
    assert all(point["is_frontier"] != beaten(point, sweep["points"], sweep["frontier"]) for point in sweep["points"] if point["x_value"] is not None)
    listed = api.get("/sweeps", base_run_id=base["id"])
    assert [item["id"] for item in listed["items"]] == [sweep["id"]]
    assert "points" not in listed["items"][0]
    assert api.get("/sweeps", model_id="inst_ldi")["items"] == []


def test_every_variant_is_checked_before_the_sweep_is_queued(api: Api, run_of: RunOf) -> None:
    base = {"base_run_id": run_of("taxable_rebalance")["id"]}
    before = api.get("/sweeps")["total_count"]
    grid = base | {"mode": "grid", "param_name": "max_turnover_pct"}
    assert pointers(api.post("/sweeps", grid | {"values": [0.1, 7.0, "x"]}, 422)) == ["#/values/1", "#/values/2"]
    assert pointers(api.post("/sweeps", grid | {"values": [0.1, 0.2, 0.1]}, 422)) == ["#/values/2"]
    assert pointers(api.post("/sweeps", grid | {"param_name": "nope", "values": [1, 2]}, 422)) == ["#/param_name"]
    assert pointers(api.post("/sweeps", base | {"mode": "presets", "preset_ids": ["default", "nope"]}, 422)) == ["#/preset_ids/1"]
    assert pointers(api.post("/sweeps", base | {"mode": "presets", "preset_ids": ["default", "default"]}, 422)) == ["#/preset_ids/1"]
    for values in ([0.1], [number / 100 for number in range(1, 17)]):
        api.post("/sweeps", grid | {"values": values}, 422)
    api.post("/sweeps", base | {"mode": "random"}, 422)
    api.post("/sweeps", grid | {"base_run_id": 999_999, "values": [0.1, 0.2]}, 404)
    api.get("/sweeps/999999", 404)
    assert api.get("/sweeps")["total_count"] == before, "a refused sweep was recorded"
