"""Solving, one job at a time, in a thread of its own, so a four-second book or a twenty-second sweep holds up no request.
A job is a row first: it is `Queued` when the request returns, and the thread moves it on.

A model with a large book is solved in worker processes, which Trellis spawns. Each imports the model and nothing of this
package, so what serves the app needs only the usual guard on its `__main__`."""

import io
import json
import logging
import sqlite3
import time
from collections.abc import Generator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager, redirect_stdout
from typing import cast

import pandas as pd
import trellis
from fi_core import logs

from trellis_studio import registry
from trellis_studio.api import problems, records, rollups
from trellis_studio.api.db import Database, now
from trellis_studio.api.launch import Launch, SweepLaunch
from trellis_studio.api.records import SolvedPoint
from trellis_studio.api.schemas import RunReceipt, SweepReceipt
from trellis_studio.api.snapshots import Snapshots
from trellis_studio.registry import StudioModel

log = logging.getLogger(__name__)
QUEUE_LIMIT = 8
"""The runs and sweeps that may be waiting or solving at once."""
LARGE_BOOK = 250
"""The portfolios from which worker processes repay the second or two they take to start."""
INTERRUPTED = "Interrupted when the server stopped. Run it again."


class Runner:
    def __init__(self, db: Database, snapshots: Snapshots) -> None:
        self._db, self._snapshots = db, snapshots
        self._thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="studio-solver")

    # queueing

    def launch(self, launch: Launch) -> RunReceipt:
        with self._db.write() as db:
            _check_room(db)
            run_id = insert_run(db, launch)
        self.start_run(run_id)
        return RunReceipt(id=run_id, status="Queued", model_id=launch.model.model_id)

    def launch_sweep(self, launch: SweepLaunch) -> SweepReceipt:
        with self._db.write() as db:
            _check_room(db)
            sweep_id = db.execute(
                "INSERT INTO sweeps (model_id, base_run_id, mode, param_name, variants, status, created_at) VALUES (?, ?, ?, ?, ?, 'Queued', ?) RETURNING id",
                (launch.model.model_id, launch.base_run_id, launch.mode, launch.param_name, records.dump_variants(launch.variants), now()),
            ).fetchone()[0]
        self._thread.submit(self._sweep, sweep_id)
        return SweepReceipt(id=sweep_id, status="Queued", model_id=launch.model.model_id)

    def start_run(self, run_id: int) -> Future[None]:
        """Solve a queued run when the thread is free."""
        return self._thread.submit(self._run, run_id)

    def recover(self) -> None:
        """Mark what a stopped server left unfinished as failed: nothing is solving it."""
        with self._db.write() as db:
            for table in ("runs", "sweeps"):
                found = db.execute(f"UPDATE {table} SET status = 'Failed', message = ?, finished_at = ? WHERE status IN ('Queued', 'Running')", (INTERRUPTED, now())).rowcount  # noqa: S608 -- the names are above
                if found:
                    log.warning("marked %s unfinished %s as failed", found, table)

    def close(self) -> None:
        """Finish the job that is solving, and give up those that wait."""
        self._thread.shutdown(wait=True, cancel_futures=True)
        self.recover()

    # solving

    def _run(self, run_id: int) -> None:
        row = self._claim("runs", run_id)
        if row is None:
            return
        start = time.perf_counter()
        try:
            model = registry.find(row["model_id"])
            snapshot_id = self._solve(model, row)
            found = records.measured(model, json.loads(row["params"]), self._snapshots, snapshot_id)
        except Exception as error:
            log.exception("run %s failed", run_id)
            self._fail("runs", run_id, error)
            return
        with self._db.write() as db:
            db.execute(
                """UPDATE runs SET status = ?, message = ?, finished_at = ?, snapshot_id = ?, accepted_count = ?, rejected_count = ?, fault_count = ?,
                   proposal_count = ?, gross_notional_usd = ?, kpis = ?, results = ? WHERE id = ?""",
                (
                    found.status,
                    "The model's code raised an error, and no portfolio was accepted." if found.status == "Failed" else "",
                    now(),
                    snapshot_id,
                    found.accepted,
                    found.rejected,
                    found.faults,
                    found.proposals,
                    found.gross_notional,
                    records.dump_kpis(found.kpis),
                    found.results.model_dump_json(),
                    run_id,
                ),
            )
        log.info("run %s of %s: %s in %.1f s", run_id, model.model_id, found.status, time.perf_counter() - start)

    def _solve(self, model: StudioModel, row: sqlite3.Row) -> str:
        """Solve a run and save its snapshot, whose id this returns."""
        params, workers = model.trellis.params.model_validate_json(row["params"]), _workers(model, row["portfolio_count"])
        with _one_job():
            if row["parent_run_id"] is not None:
                ran = trellis.replay(model.trellis, self._saved(row["parent_run_id"]), params=params, workers=workers, snapshots=self._snapshots.root, env_file=None)
            else:
                # PORT: `data` is the committed synthetic market. Leave it out, and give `env_file` or set `FI_ENVIRONMENT`,
                # to read each dataset from the warehouse for the run's date.
                ran = trellis.run(
                    model.trellis,
                    params=params,
                    portfolios=None if row["portfolios"] is None else json.loads(row["portfolios"]),
                    as_of=row["as_of_date"],
                    data=model.fixture,
                    workers=workers,
                    snapshots=self._snapshots.root,
                    env_file=None,
                )
        if ran.run_id is None:
            msg = "the run was not saved"
            raise RuntimeError(msg)
        return ran.run_id

    def _sweep(self, sweep_id: int) -> None:
        row = self._claim("sweeps", sweep_id)
        if row is None:
            return
        start = time.perf_counter()
        try:
            points = self._points(registry.find(row["model_id"]), row)
        except Exception as error:
            log.exception("sweep %s failed", sweep_id)
            self._fail("sweeps", sweep_id, error)
            return
        with self._db.write() as db:
            db.execute("UPDATE sweeps SET status = 'Completed', finished_at = ?, points = ? WHERE id = ?", (now(), records.dump_points(points), sweep_id))
        log.info("sweep %s of %s: %s points in %.1f s", sweep_id, row["model_id"], len(points), time.perf_counter() - start)

    def _points(self, model: StudioModel, row: sqlite3.Row) -> list[SolvedPoint]:
        variants = records.variants_of(row)
        with self._db.read() as db:
            count = records.run_row(db, row["base_run_id"])["portfolio_count"]
        with _one_job():
            swept = trellis.sweep(
                model.trellis,
                self._saved(row["base_run_id"]),
                params=[variant.params for variant in variants],
                workers=_workers(model, count),
                snapshots=self._snapshots.root,
                env_file=None,
            )
        return sweep_points(model, swept, len(variants))

    def _saved(self, run_id: int) -> str:
        """Where a run's snapshot is."""
        with self._db.read() as db:
            return str(self._snapshots.path(records.solved(records.run_row(db, run_id))))

    # moving a job on

    def _claim(self, table: str, job_id: int) -> sqlite3.Row | None:
        """Take a queued job, or None when it is no longer queued."""
        with self._db.write() as db:
            claimed = db.execute(
                f"UPDATE {table} SET status = 'Running', started_at = ? WHERE id = ? AND status = 'Queued' RETURNING *",  # noqa: S608 -- the two callers name the table
                (now(), job_id),
            ).fetchone()
            return cast("sqlite3.Row | None", claimed)

    def _fail(self, table: str, job_id: int, error: Exception) -> None:
        message = str(error) if isinstance(error, problems.RefusedError) else f"{type(error).__name__}: {error}"
        with self._db.write() as db:
            db.execute(f"UPDATE {table} SET status = 'Failed', message = ?, finished_at = ? WHERE id = ?", (message[:2_000], now(), job_id))  # noqa: S608 -- as above


def insert_run(db: sqlite3.Connection, launch: Launch) -> int:
    """Record a run as queued, inside the caller's transaction."""
    made = db.execute(
        """INSERT INTO runs (model_id, label, preset_id, params, as_of_date, portfolios, parent_run_id, sweep_id, variant_index, status, created_at, portfolio_count)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Queued', ?, ?) RETURNING id""",
        (
            launch.model.model_id,
            launch.label,
            launch.preset_id,
            json.dumps(launch.params),
            launch.as_of_date.isoformat(),
            None if launch.portfolios is None else json.dumps(launch.portfolios),
            launch.parent_run_id,
            launch.sweep_id,
            launch.variant_index,
            now(),
            launch.portfolio_count,
        ),
    ).fetchone()
    return int(made["id"])


def jobs(db: sqlite3.Connection) -> tuple[int, int]:
    """How many jobs are solving, and how many wait."""
    running, queued = db.execute(
        "SELECT COALESCE(SUM(status = 'Running'), 0), COALESCE(SUM(status = 'Queued'), 0) FROM (SELECT status FROM runs UNION ALL SELECT status FROM sweeps)"
    ).fetchone()
    return int(running), int(queued)


def _check_room(db: sqlite3.Connection) -> None:
    if sum(jobs(db)) >= QUEUE_LIMIT:
        raise problems.queue_full(f"{QUEUE_LIMIT} runs and sweeps are already waiting. Try again when one has finished.")


def _workers(model: StudioModel, portfolio_count: int) -> int:
    return model.spec.recommended_workers if portfolio_count >= LARGE_BOOK else 1


@contextmanager
def _one_job() -> Generator[None]:
    """Keep Trellis' printed summary, a line per portfolio, out of the server's output, and its run's id off the log lines
    that follow."""
    try:
        with redirect_stdout(io.StringIO()):
            yield
    finally:
        logs.unbind("run_id", "model")


def sweep_points(model: StudioModel, swept: pd.DataFrame, count: int) -> list[SolvedPoint]:
    """Apply the model's declared axes and frontier once for either execution backend."""
    spec = model.spec.sweep
    # Trellis returns the variants in the order given, each with every portfolio
    size, left = divmod(len(swept), count)
    if left:
        msg = f"the sweep returned {len(swept)} rows for {count} variants"
        raise RuntimeError(msg)
    blocks = [swept.iloc[place * size : (place + 1) * size] for place in range(count)]
    accepted = [block[block["accepted"].astype(bool)] for block in blocks]
    faults = [sum(rollups.is_fault(str(reasons)) for reasons in block.loc[~block["accepted"].astype(bool), "reasons"]) for block in blocks]
    axes = [(rollups.along(kept, spec.x), rollups.along(kept, spec.y)) for kept in accepted]
    best = rollups.efficient([None if x is None or y is None else (x, y) for x, y in axes], spec.frontier)
    return [
        SolvedPoint(
            x_value=x,
            y_value=y,
            table_values={axis.metric: rollups.along(kept, axis) for axis in spec.table_metrics},
            accepted_count=len(kept),
            rejected_count=len(block) - len(kept) - faulty,
            fault_count=faulty,
            seconds=float(block["seconds"].sum()),
            is_frontier=on_frontier,
        )
        for block, kept, faulty, (x, y), on_frontier in zip(blocks, accepted, faults, axes, best, strict=True)
    ]
