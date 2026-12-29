"""The saved runs on disk: opened once, and their tables and Arrow streams kept while they are in use. A finished run never
changes, so nothing here goes stale."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import pandas as pd
import pyarrow as pa
import trellis

from trellis_worker import registry
from trellis_worker.analysis import SavedRun, SavedTables
from trellis_worker.registry import StudioModel
from trellis_worker.results import problems
from trellis_worker.results.arrow_ipc import arrow_bytes
from trellis_worker.results.cache import Cache

MEGABYTE = 1024 * 1024
OPEN_RUNS = 16
STREAMS = 128
STREAM_BYTES = 256 * MEGABYTE


@dataclass(frozen=True)
class Everyone:
    """A saved run as analysis reads it, with the rows of the portfolios it rejected as well, so a rule's failures count."""

    run: trellis.OpenedRun

    @property
    def inputs(self) -> SavedTables:
        return self.run.inputs

    @property
    def tables(self) -> SavedTables:
        return self.run.all

    @property
    def metrics(self) -> pd.DataFrame:
        return self.run.metrics

    @property
    def portfolios(self) -> pd.DataFrame:
        return self.run.portfolios

    @property
    def reasons(self) -> pd.DataFrame:
        return self.run.reasons


class Snapshots:
    """Every snapshot under `root`, by its id."""

    def __init__(self, root: Path, other: Path | None = None) -> None:
        self.other = other
        self.root = root
        self._runs: Cache[str, trellis.OpenedRun] = Cache(OPEN_RUNS)
        self._tables: Cache[str, Mapping[str, pa.Table]] = Cache(OPEN_RUNS)
        self._streams: Cache[tuple[int, str], bytes] = Cache(STREAMS, most_bytes=STREAM_BYTES, size=len)

    def path(self, snapshot_id: str) -> Path:
        folder = self.root / snapshot_id
        if not folder.is_dir() and self.other is not None:
            folder = self.other / snapshot_id
        if not folder.is_dir():
            raise problems.not_found(f"Snapshot {snapshot_id} is no longer on disk.")
        return folder

    def open(self, snapshot_id: str) -> trellis.OpenedRun:
        return self._runs.get(snapshot_id, lambda: trellis.open_run(self.path(snapshot_id), env_file=None))

    def tables(self, model: StudioModel, snapshot_id: str) -> Mapping[str, pa.Table]:
        """Every table the model's views draw, by name."""
        return self._tables.get(snapshot_id, lambda: registry.extract_analysis_datasets(model.model_id, self.open(snapshot_id)))

    def stream(self, model: StudioModel, run_id: int, snapshot_id: str, dataset: str) -> bytes:
        """One of those tables as an Arrow IPC stream."""
        return self._streams.get((run_id, dataset), lambda: arrow_bytes(self.table(model, snapshot_id, dataset)))

    def table(self, model: StudioModel, snapshot_id: str, dataset: str) -> pa.Table:
        tables = self.tables(model, snapshot_id)
        if dataset not in tables:
            raise problems.not_found(f"{model.model_id} has no dataset {dataset!r}: it has {', '.join(tables)}.")
        return tables[dataset]


def all_checks(model: StudioModel, run: SavedRun, dataset: str) -> pd.DataFrame:
    """The rule checks of every portfolio a run solved, those it rejected included."""
    return cast("pd.DataFrame", model.module.build_analysis_datasets(run)[dataset].to_pandas())
