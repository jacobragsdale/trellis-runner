"""What is committed is what the market makes: the same fixtures and params, to the last value."""

import json

import pyarrow.parquet as pq
import pytest
from helpers import MODELS, fixture_folder

from trellis_examples.regenerate import fixture_tables, param_files


@pytest.mark.parametrize("model_id", MODELS)
def test_the_committed_fixture_is_the_one_the_market_makes(model_id: str) -> None:
    folder = fixture_folder(model_id)
    made = fixture_tables(model_id)
    assert {file.stem for file in folder.glob("*.parquet")} == set(made)
    for name, table in made.items():
        committed = pq.read_table(folder / f"{name}.parquet")
        assert committed.equals(table), f"{name} differs: run `python -m trellis_examples.regenerate {model_id}`"
    assert json.loads((folder / "fixture.json").read_text(encoding="utf-8")) == {"as_of_date": "2026-10-16"}


@pytest.mark.parametrize("model_id", MODELS)
def test_the_committed_params_are_the_presets(model_id: str) -> None:
    folder = fixture_folder(model_id).parents[1] / "params"
    assert {file.stem: file.read_text(encoding="utf-8") for file in folder.glob("*.json")} == param_files(model_id)
