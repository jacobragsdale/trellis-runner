"""Fixtures the tests share: one saved run of each model on its fixture, made the first time a test asks."""

from collections.abc import Callable
from pathlib import Path

import pyarrow as pa
import pytest
import trellis
from helpers import fixture_folder, module, saved_id

from trellis_worker import registry


@pytest.fixture(scope="session")
def snapshots(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("snapshots")


@pytest.fixture(scope="session")
def saved(snapshots: Path) -> Callable[[str], trellis.OpenedRun]:
    """A model's run with its default params on its fixture, saved and opened."""
    runs: dict[str, trellis.OpenedRun] = {}

    def open_once(model_id: str) -> trellis.OpenedRun:
        if model_id not in runs:
            run = trellis.run(module(model_id), data=fixture_folder(model_id), snapshots=snapshots, env_file=None, workers=4 if model_id == "muni_ladder" else 1)
            runs[model_id] = trellis.open_run(saved_id(run), snapshots=snapshots, env_file=None)
        return runs[model_id]

    return open_once


@pytest.fixture(scope="session")
def analysed(saved: Callable[[str], trellis.OpenedRun]) -> Callable[[str], dict[str, pa.Table]]:
    """The analysis tables of that run."""
    found: dict[str, dict[str, pa.Table]] = {}

    def extract_once(model_id: str) -> dict[str, pa.Table]:
        if model_id not in found:
            found[model_id] = registry.extract_analysis_datasets(model_id, saved(model_id))
        return found[model_id]

    return extract_once
