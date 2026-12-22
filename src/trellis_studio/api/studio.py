"""What the routes share: the app's records, the saved runs, and the thread that solves."""

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Self, cast

from fastapi import Depends, Query, Request

from trellis_studio.api import catalog, records, seeding
from trellis_studio.api.blotter import Blotter, Blotters
from trellis_studio.api.catalog import Books
from trellis_studio.api.db import Database
from trellis_studio.api.diffing import Diffs
from trellis_studio.api.runner import Runner
from trellis_studio.api.schemas import MAX_ID, RunDetail
from trellis_studio.api.snapshots import Snapshots
from trellis_studio.registry import StudioModel


@dataclass(frozen=True)
class SolvedRun:
    """A run with results, its model, and its snapshot."""

    model: StudioModel
    detail: RunDetail
    snapshot_id: str


@dataclass(frozen=True)
class Studio:
    """One server's state, made as it starts."""

    db: Database
    snapshots: Snapshots
    books: Books
    blotters: Blotters
    diffs: Diffs
    runner: Runner

    @classmethod
    def open(cls, state_dir: Path, *, seed: bool) -> Self:
        """Take up the records under `state_dir`, or begin them. What a stopped server was solving is marked failed, and an
        empty app is seeded before the first request is answered."""
        folder = state_dir.resolve()
        (folder / "snapshots").mkdir(parents=True, exist_ok=True)
        db, snapshots = Database(folder / "studio.db"), Snapshots(folder / "snapshots")
        studio = cls(db=db, snapshots=snapshots, books=Books(), blotters=Blotters(snapshots), diffs=Diffs(snapshots), runner=Runner(db, snapshots))
        db.create()
        if seed:
            seeding.forget_unfinished(db)
        studio.runner.recover()
        if seed:
            seeding.seed(db, studio.runner, studio.books)
        return studio

    def solved(self, run_id: int) -> SolvedRun:
        """A run whose results can be read, or a 404 or 409 that says why not."""
        with self.db.read() as db:
            row = records.run_row(db, run_id)
        return SolvedRun(catalog.find(row["model_id"]), records.run_detail(row), records.solved(row))

    def blotter(self, run_id: int) -> tuple[SolvedRun, Blotter]:
        run = self.solved(run_id)
        return run, self.blotters.of(run.model, run.snapshot_id)


def _studio(request: Request) -> Studio:
    return cast("Studio", request.app.state.studio)


CurrentStudio = Annotated[Studio, Depends(_studio)]
Limit = Annotated[int, Query(ge=1, le=500, description="The most items to return.")]
Offset = Annotated[int, Query(ge=0, le=MAX_ID, description="How many matching items to skip.")]
Search = Annotated[str | None, Query(max_length=100, description="Text to find anywhere in an item, whatever its case.")]
Sort = Annotated[str | None, Query(max_length=100, description="A column to sort by; `-` before it for descending.")]
