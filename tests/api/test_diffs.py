"""Two runs compared, checked against the runs' own proposals."""

from collections.abc import Callable
from typing import Any

import pytest
from api_client import Api
from helpers import MODELS

from trellis_studio import registry

type RunOf = Callable[..., dict[str, Any]]
TRADED = ("face_usd", "limit_price", "net_money_usd")


@pytest.mark.parametrize("model_id", MODELS)
def test_two_presets_of_every_model_compare(api: Api, run_of: RunOf, model_id: str) -> None:
    spec = registry.view_spec(model_id)
    base, compare = (run_of(model_id, preset.id) for preset in spec.presets[:2])
    runs = {"base_run_id": base["id"], "compare_run_id": compare["id"]}
    diff = api.get("/diffs", **runs, limit=500)
    assert (diff["base_run"]["id"], diff["compare_run"]["id"]) == (base["id"], compare["id"])
    changed = {name for name in base["params"] if base["params"][name] != compare["params"][name]}
    assert {param["name"].split(".")[0] for param in diff["param_diffs"]} == changed
    assert [kpi["metric"] for kpi in diff["kpi_diffs"]] == [axis.metric for axis in spec.diff.headline_metrics]
    for kpi in diff["kpi_diffs"]:
        assert kpi["delta"] == pytest.approx(kpi["compare"] - kpi["base"])

    # every trade of either run is there once, and added, removed and kept ones add up to each run
    trades, summary = diff["trade_diffs"]["items"], diff["trade_diff_summary"]
    kinds = {kind: [trade for trade in trades if trade["change_type"] == kind] for kind in ("added", "removed", "modified", "unchanged")}
    assert {kind: len(found) for kind, found in kinds.items()} == {kind: summary[f"{kind}_count"] for kind in kinds}
    assert len(trades) == diff["trade_diffs"]["total_count"]
    both = summary["modified_count"] + summary["unchanged_count"]
    assert summary["removed_count"] + both == base["proposal_count"]
    assert summary["added_count"] + both == compare["proposal_count"]
    assert summary["base_gross_usd"] == pytest.approx(base["gross_notional_usd"])
    assert summary["delta_gross_usd"] == pytest.approx(compare["gross_notional_usd"] - base["gross_notional_usd"])
    assert sum(trade["delta_face_usd"] for trade in trades) == pytest.approx(summary["delta_gross_usd"])
    assert all(trade["base"] is None and trade["compare"] for trade in kinds["added"])
    assert all(trade["compare"] is None and trade["base"] for trade in kinds["removed"])
    assert all(trade["changed_columns"] for trade in kinds["modified"])
    assert not any(trade["changed_columns"] or trade["delta_face_usd"] for trade in kinds["unchanged"])

    table = api.table("/diffs/analysis", **runs, kind="trades")
    assert table.num_rows == len(trades)
    assert table["change_type"].to_pylist() == [trade["change_type"] for trade in trades]
    assert table["delta_face_usd"].to_pylist() == pytest.approx([trade["delta_face_usd"] for trade in trades])
    assert table.schema.field("compare_face_usd").metadata[b"basis.format"] == table.schema.field("base_face_usd").metadata[b"basis.format"]
    for name in (name for name in spec.diff.trade_diff_columns if name in table.schema.names and name not in spec.diff.trade_key):
        said = [tuple(side[name] for side in (trade["base"], trade["compare"]) if side is not None) for trade in trades]
        assert table[name].to_pylist() == [" → ".join(dict.fromkeys(found)) for found in said], "text is shown once, unless it changed"
    assert "issuer_name" in table.schema.names
    assert "base_issuer_name" not in table.schema.names
    breakdown = api.table("/diffs/analysis", **runs, kind="breakdown")
    assert breakdown["delta"].to_pylist() == [row["delta"] for row in diff["breakdown_diffs"]]
    assert breakdown.schema.names == [spec.diff.dimension_column, "base_value", "compare_value", "delta"]
    if spec.diff.metric_rollup == "sum":
        assert all(row["delta"] == pytest.approx(row["compare_value"] - row["base_value"]) for row in diff["breakdown_diffs"])


def test_a_run_and_itself_do_not_differ(api: Api, run_of: RunOf) -> None:
    run = run_of("ins_alm_rebal")
    diff = api.get("/diffs", base_run_id=run["id"], compare_run_id=run["id"], change_type="changed")
    assert diff["param_diffs"] == diff["trade_diffs"]["items"] == diff["portfolio_transitions"]["changed_portfolios"] == []
    assert diff["trade_diff_summary"]["unchanged_count"] == run["proposal_count"]
    assert {kpi["delta"] for kpi in diff["kpi_diffs"]} == {0.0}
    assert {row["delta"] for row in diff["breakdown_diffs"]} == {0.0}


def test_portfolios_that_changed_sides_say_why(api: Api, run_of: RunOf) -> None:
    base, compare = run_of("muni_tlh"), run_of("muni_tlh", "high_conviction")
    there = api.get("/diffs", base_run_id=base["id"], compare_run_id=compare["id"])["portfolio_transitions"]
    assert there["newly_rejected"] == compare["rejected_count"] > 0
    assert (there["newly_accepted"], there["stayed_accepted"]) == (0, compare["accepted_count"])
    assert all(change["reason"] and (change["base_status"], change["compare_status"]) == ("accepted", "rejected") for change in there["changed_portfolios"])
    back = api.get("/diffs", base_run_id=compare["id"], compare_run_id=base["id"])["portfolio_transitions"]
    assert back["newly_accepted"] == there["newly_rejected"]


def test_runs_of_different_portfolios_say_so(api: Api, run_of: RunOf) -> None:
    whole = run_of("taxable_cash")
    everyone = [item["portfolio_id"] for item in api.get(f"/runs/{whole['id']}/portfolios")["items"]]
    some = api.run("taxable_cash", portfolios=everyone[:3])
    moves = api.get("/diffs", base_run_id=whole["id"], compare_run_id=some["id"])["portfolio_transitions"]
    assert (moves["stayed_accepted"], moves["only_in_base"], moves["only_in_compare"]) == (3, len(everyone) - 3, 0)
    assert {change["compare_status"] for change in moves["changed_portfolios"]} == {None}


def test_trades_are_filtered_and_paged(api: Api, run_of: RunOf) -> None:
    runs = {"base_run_id": run_of("taxable_rebalance")["id"], "compare_run_id": run_of("taxable_rebalance", "low_turnover")["id"]}
    everything = api.get("/diffs", **runs, limit=500)["trade_diffs"]["items"]
    for kind in ("added", "removed", "modified", "unchanged"):
        found = api.get("/diffs", **runs, change_type=kind, limit=500)["trade_diffs"]
        assert found["items"] == [trade for trade in everything if trade["change_type"] == kind]
    changed = api.get("/diffs", **runs, change_type="changed", limit=500)["trade_diffs"]
    assert changed["items"] == [trade for trade in everything if trade["change_type"] != "unchanged"]
    assert everything[: len(changed["items"])] == changed["items"], "an unchanged trade comes before a changed one"
    page = api.get("/diffs", **runs, limit=3, offset=2)["trade_diffs"]
    assert page["items"] == everything[2:5]
    client = everything[0]["key"]["portfolio_id"]
    assert {trade["key"]["portfolio_id"] for trade in api.get("/diffs", **runs, search=client.lower())["trade_diffs"]["items"]} == {client}
    api.get("/diffs", 422, **runs, change_type="nope")


def test_only_two_finished_runs_of_one_model_compare(api: Api, run_of: RunOf) -> None:
    one, other = run_of("muni_tlh")["id"], run_of("taxable_cash")["id"]
    for path, more in (("/diffs", {}), ("/diffs/analysis", {"kind": "trades"})):
        assert api.get(path, 422, base_run_id=one, compare_run_id=other, **more)["errors"][0]["parameter"] == "compare_run_id"
        api.get(path, 404, base_run_id=one, compare_run_id=999_999, **more)
        api.get(path, 422, base_run_id=one, **more)
    api.get("/diffs/analysis", 422, base_run_id=one, compare_run_id=one, kind="nope")
