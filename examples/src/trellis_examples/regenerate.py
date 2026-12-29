"""Writes the files that are made, not written: each model's fixture, from the synthetic market, and its params files,
from its defaults and presets.

    uv run python -m trellis_examples.regenerate              # every model
    uv run python -m trellis_examples.regenerate muni_ladder  # one

The same code writes the same data, and `tests/test_regenerate.py` fails when what is committed is not it."""

import json
import sys
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from fi_core.data.row import conform
from trellis.contract import declared

from trellis_examples.market.curves import AS_OF
from trellis_examples.market.fixtures import FIXTURES

MODELS = Path(__file__).parent / "models"


def fixture_tables(model_id: str) -> dict[str, pa.Table]:
    """A table per dataset of the model, validated by the dataset's row as a load validates it."""
    datasets = {dataset.name: dataset for dataset in declared(import_module(f"trellis_examples.models.{model_id}.model").Data).values()}
    frames: Mapping[str, pd.DataFrame] = FIXTURES[model_id]()
    if set(frames) != set(datasets):
        msg = f"{model_id} reads {sorted(datasets)}, and its fixture makes {sorted(frames)}"
        raise ValueError(msg)
    return {name: conform(frames[name], dataset.row, name=name, key=dataset.key)[0] for name, dataset in datasets.items()}


def param_files(model_id: str) -> dict[str, str]:
    """The text of each params file: the defaults, with a preset's changes."""
    model = import_module(f"trellis_examples.models.{model_id}.model")
    defaults = model.Params().model_dump(mode="json")
    return {preset.id: json.dumps(defaults | preset.params, indent=2) + "\n" for preset in model.describe_views().presets}


def write(model_id: str) -> None:
    folder = MODELS / model_id
    fixture = folder / "tests" / "fixture"
    fixture.mkdir(parents=True, exist_ok=True)
    (folder / "params").mkdir(exist_ok=True)
    (fixture / "fixture.json").write_text(json.dumps({"as_of_date": AS_OF.isoformat()}) + "\n", encoding="utf-8")
    for name, table in fixture_tables(model_id).items():
        pq.write_table(table, fixture / f"{name}.parquet", compression="zstd")
    for name, text in param_files(model_id).items():
        (folder / "params" / f"{name}.json").write_text(text, encoding="utf-8")


def main(model_ids: list[str]) -> None:
    for model_id in model_ids or sorted(FIXTURES):
        write(model_id)
        sys.stdout.write(f"wrote {model_id}\n")


if __name__ == "__main__":
    main(sys.argv[1:])
