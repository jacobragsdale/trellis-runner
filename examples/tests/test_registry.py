import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pyarrow as pa
import pytest
import trellis
from helpers import MODELS, fixture, fixture_folder, fixture_of, saved_id

from trellis_worker import registry

type Saved = Callable[[str], trellis.OpenedRun]
KINDS = {"money", "number", "pct", "bps", "price", "date"}

type Analysed = Callable[[str], dict[str, pa.Table]]


def test_the_catalog_lists_every_model_once_by_mandate_and_direction() -> None:
    catalog = registry.catalog()
    assert sorted(model.model_id for model in catalog) == sorted(MODELS)
    assert [model.mandate for model in catalog] == sorted((model.mandate for model in catalog), key=registry.MANDATES.index)
    assert all(model.owner.startswith("Contoso") and model.has_fixture for model in catalog)
    json.dumps([model.model_dump(mode="json") for model in catalog])


def test_only_the_allocator_plans_and_keeps_state() -> None:
    assert [model.model_id for model in registry.catalog() if model.uses_plan or model.uses_state] == ["inst_allocator"]


@pytest.mark.parametrize("model_id", MODELS)
def test_a_description_covers_the_params_and_the_tables(model_id: str) -> None:
    described = registry.describe(model_id)
    params, results = described["params"], described["results"]
    assert isinstance(params, dict)
    assert isinstance(results, dict)
    assert set(params["properties"]) == {field for group in registry.view_spec(model_id).params_ui for field in (one.name for one in group.fields)}
    assert {"proposals", "compliance"} <= set(results)


@pytest.mark.parametrize("model_id", MODELS)
def test_a_presets_params_are_the_committed_file(model_id: str) -> None:
    folder = registry.find(model_id).trellis.directory / "params"
    ids = {preset.id for preset in registry.presets(model_id)}
    assert {file.stem for file in folder.glob("*.json")} == ids
    for preset_id in ids:
        committed = json.loads((folder / f"{preset_id}.json").read_text(encoding="utf-8"))
        assert registry.find(model_id).params(preset_id).model_dump(mode="json") == committed


def test_an_unknown_model_or_preset_is_named() -> None:
    with pytest.raises(LookupError, match="no model 'nothing'"):
        registry.find("nothing")
    with pytest.raises(LookupError, match="no preset 'nothing'"):
        registry.find("muni_tlh").params("nothing")


def test_finding_a_model_imports_no_other() -> None:
    code = "import sys; from trellis_worker import registry; registry.find('muni_tlh'); print(*sys.modules)"
    ran = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert {name.split(".")[2] for name in ran.stdout.split() if name.startswith("trellis_examples.models.")} == {"muni_tlh"}


@pytest.mark.parametrize("model_id", MODELS)
def test_the_analysis_tables_carry_their_formats_and_dictionaries(model_id: str, analysed: Analysed) -> None:
    spec = registry.view_spec(model_id)
    tables = analysed(model_id)
    assert list(tables) == [dataset.name for dataset in spec.datasets]
    formatted = 0
    for dataset in spec.datasets:
        schema = tables[dataset.name].schema
        for column in dataset.columns:
            field = schema.field(column.name)
            metadata = field.metadata or {}
            if column.format is not None:
                assert json.loads(metadata[b"basis.format"])["kind"] in KINDS
                formatted += 1
            if column.dtype == "string" and column.name not in {"proposal_id", "lot_id", "pair_id"}:
                assert pa.types.is_dictionary(field.type), f"{dataset.name}.{column.name} repeats, so it is a dictionary"
    assert formatted > 10


@pytest.mark.parametrize("model_id", MODELS)
def test_a_table_survives_arrow_ipc(model_id: str, analysed: Analysed) -> None:
    for table in analysed(model_id).values():
        sink = pa.BufferOutputStream()
        with pa.ipc.new_stream(sink, table.schema) as writer:
            writer.write_table(table)
        assert pa.ipc.open_stream(sink.getvalue()).read_all().equals(table, check_metadata=True)


@pytest.mark.parametrize("model_id", MODELS)
def test_a_portfolios_own_tables_name_it(model_id: str, saved: Saved, analysed: Analysed) -> None:
    accepted = set(saved(model_id).portfolios["portfolio_id"])
    for name, table in analysed(model_id).items():
        if "portfolio_id" in table.schema.names:
            assert set(table.column("portfolio_id").to_pylist()) <= accepted, name


def test_a_run_of_another_model_is_refused(saved: Saved) -> None:
    with pytest.raises(ValueError, match="taxable_cash"):
        registry.extract_analysis_datasets("taxable_cash", saved("muni_tlh"))


IMPOSSIBLE = {"taxable_cash": {"min_invested_pct": 1.0, "max_issuer_pct": 0.005, "max_dts_ratio": 0.5}, "inst_allocator": {"max_issuer_pct": 0.001}}
"""Params that reject accounts, where no preset does, or does only because the accounts share an inventory."""


@pytest.mark.parametrize("model_id", MODELS)
def test_a_run_that_accepts_nobody_still_has_every_table(model_id: str, tmp_path: Path, analysed: Analysed) -> None:
    model = registry.find(model_id)
    rejecting = next((found.id for found in model.spec.presets if found.expects_rejections), None)
    params = model.trellis.params(**IMPOSSIBLE[model_id]) if model_id in IMPOSSIBLE else model.params(rejecting or "default")
    ids = list(fixture(model_id).portfolio_ids or [])[:200]
    status = trellis.solve(model.trellis, fixture_of(model_id, ids), params, workers=1).status
    rejected = status.loc[status["status"] == "rejected", "portfolio_id"].tolist()[:2]
    run = trellis.run(model.trellis, params=params, portfolios=rejected, data=fixture_folder(model_id), snapshots=tmp_path, env_file=None, workers=1)
    assert set(run.status["status"]) == {"rejected"}
    empty = registry.extract_analysis_datasets(model_id, trellis.open_run(saved_id(run), snapshots=tmp_path, env_file=None))
    assert {name: table.schema for name, table in empty.items()} == {name: table.schema for name, table in analysed(model_id).items()}
    assert empty["proposals"].num_rows == 0


def test_only_a_model_that_describes_its_state_names_what_is_shared(saved: Saved, snapshots: Path) -> None:
    allocator = registry.find("inst_allocator")
    run = saved("inst_allocator")
    portfolio = run.info.portfolios[0]
    state = trellis.state_before(allocator.trellis, run.info.run_id, portfolio_id=portfolio, snapshots=snapshots, env_file=None)
    offered = run.inputs["dealer_offers"].groupby("bond_id", observed=True)["offered_usd"].sum()
    assert {one.id: one.amount for one in allocator.resources(run, state)} == offered.to_dict(), "before anyone buys, all that is offered is left"
    assert registry.find("muni_tlh").resources(saved("muni_tlh"), None) == ()
