"""The app's own records: runs, sweeps, orders and the audit of each order check. What a run decided is in its snapshot,
which never changes; this holds what the lists show, and who ordered what.

Readers never wait: the file is in WAL mode. Every write takes the writer's lock as it begins (`BEGIN IMMEDIATE`), so two
requests cannot each read, then both write, and an error undoes the whole of it.

PORT: SQLite serves one process on one machine. For several, give `Database` the same three methods over the internal
SQL Server; the statements elsewhere are plain SQL but for `RETURNING`, the partial index and
`casefold`, which `_connect` adds since SQLite's own `lower` leaves an accented capital as it is."""

import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

VERSION = 1
SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_id TEXT NOT NULL,
    label TEXT NOT NULL,
    preset_id TEXT,
    params TEXT NOT NULL,
    as_of_date TEXT NOT NULL,
    portfolios TEXT,
    parent_run_id INTEGER REFERENCES runs (id),
    sweep_id INTEGER REFERENCES sweeps (id),
    variant_index INTEGER,
    status TEXT NOT NULL CHECK (status IN ('Queued', 'Running', 'Completed', 'Partial', 'Rejected', 'Failed')),
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    snapshot_id TEXT UNIQUE,
    portfolio_count INTEGER NOT NULL,
    accepted_count INTEGER NOT NULL DEFAULT 0,
    rejected_count INTEGER NOT NULL DEFAULT 0,
    fault_count INTEGER NOT NULL DEFAULT 0,
    proposal_count INTEGER NOT NULL DEFAULT 0,
    gross_notional_usd REAL NOT NULL DEFAULT 0,
    kpis TEXT NOT NULL DEFAULT '[]',
    results TEXT
) STRICT;
CREATE INDEX IF NOT EXISTS ix_runs_model ON runs (model_id, id);

CREATE TABLE IF NOT EXISTS sweeps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model_id TEXT NOT NULL,
    base_run_id INTEGER NOT NULL REFERENCES runs (id),
    mode TEXT NOT NULL CHECK (mode IN ('grid', 'presets')),
    param_name TEXT,
    variants TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('Queued', 'Running', 'Completed', 'Failed')),
    message TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    points TEXT NOT NULL DEFAULT '[]'
) STRICT;
CREATE INDEX IF NOT EXISTS ix_sweeps_base ON sweeps (base_run_id);

CREATE TABLE IF NOT EXISTS order_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES runs (id),
    idempotency_key TEXT UNIQUE,
    request_hash TEXT NOT NULL,
    ticket_count INTEGER NOT NULL,
    gross_face_usd INTEGER NOT NULL,
    est_net_cents INTEGER NOT NULL,
    created_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES order_batches (id),
    run_id INTEGER NOT NULL REFERENCES runs (id),
    portfolio_id TEXT NOT NULL,
    proposal_id TEXT NOT NULL,
    bond_id TEXT NOT NULL,
    issuer_name TEXT,
    side TEXT NOT NULL CHECK (side IN ('Buy', 'Sell')),
    face_usd INTEGER NOT NULL CHECK (face_usd > 0),
    proposed_face_usd INTEGER NOT NULL,
    limit_ticks INTEGER NOT NULL CHECK (limit_ticks > 0),
    proposed_ticks INTEGER NOT NULL,
    est_net_cents INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'Active' CHECK (status IN ('Active', 'Cancelled')),
    submitted_at TEXT NOT NULL,
    cancelled_at TEXT,
    CHECK ((status = 'Cancelled') = (cancelled_at IS NOT NULL))
) STRICT;
CREATE UNIQUE INDEX IF NOT EXISTS uq_active_order ON orders (run_id, portfolio_id, proposal_id) WHERE status = 'Active';
CREATE INDEX IF NOT EXISTS ix_orders_run ON orders (run_id, status);
CREATE INDEX IF NOT EXISTS ix_orders_batch ON orders (batch_id);

CREATE TABLE IF NOT EXISTS compliance_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('submitted', 'refused', 'cancelled')),
    run_id INTEGER NOT NULL REFERENCES runs (id),
    order_id INTEGER REFERENCES orders (id),
    portfolio_id TEXT NOT NULL,
    proposal_id TEXT NOT NULL,
    checks TEXT NOT NULL
) STRICT;
CREATE INDEX IF NOT EXISTS ix_audit_order ON compliance_audit (order_id);

CREATE TABLE IF NOT EXISTS seeds (
    model_id TEXT NOT NULL,
    preset_id TEXT NOT NULL,
    run_id INTEGER REFERENCES runs (id),
    PRIMARY KEY (model_id, preset_id)
) STRICT;
"""


def now() -> str:
    """The time, in UTC, as every column holds it."""
    return datetime.now(UTC).isoformat()


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    def create(self) -> None:
        """Make the tables a new file lacks. A file of another version is refused rather than misread."""
        connection = self._connect()
        try:
            found = connection.execute("PRAGMA user_version").fetchone()[0]
            if found not in (0, VERSION):
                msg = f"{self.path} is version {found} of the app's records, and this code reads version {VERSION}: move it aside, or give another state folder"
                raise RuntimeError(msg)
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)
            connection.execute(f"PRAGMA user_version = {VERSION}")
        finally:
            connection.close()

    @contextmanager
    def read(self) -> Generator[sqlite3.Connection]:
        """One consistent view of the records, however many statements read it."""
        with self._transaction("BEGIN") as connection:
            yield connection

    @contextmanager
    def write(self) -> Generator[sqlite3.Connection]:
        """The only writer until the block ends: all of what it wrote is kept, or, if it raises, none."""
        with self._transaction("BEGIN IMMEDIATE") as connection:
            yield connection

    @contextmanager
    def _transaction(self, begin: str) -> Generator[sqlite3.Connection]:
        connection = self._connect()
        try:
            connection.execute(begin)
            try:
                yield connection
            except BaseException:
                if connection.in_transaction:
                    connection.execute("ROLLBACK")
                raise
            connection.execute("COMMIT")
        finally:
            connection.close()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, isolation_level=None)  # transactions are begun and ended by hand, above
        connection.row_factory = sqlite3.Row
        connection.create_function("casefold", 1, str.casefold, deterministic=True)
        connection.execute("PRAGMA busy_timeout = 10000")
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA synchronous = NORMAL")
        return connection
