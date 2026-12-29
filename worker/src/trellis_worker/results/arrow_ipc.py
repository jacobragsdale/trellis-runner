"""Arrow IPC streams shared between Jobs and served directly to the UI."""

from pathlib import Path
from typing import cast

import pyarrow as pa

FIRST_ROWS = 2_048
BATCH_ROWS = 65_536


def read_arrow(path: Path) -> pa.Table:
    with pa.memory_map(str(path), "r") as source:
        return cast("pa.Table", pa.ipc.open_stream(source).read_all())


def write_arrow(table: pa.Table, path: Path) -> None:
    """Unify dictionaries and send a small first batch so the UI can start rendering early."""
    table = table.unify_dictionaries()
    with pa.OSFile(str(path), "wb") as sink, pa.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table.slice(0, FIRST_ROWS))
        writer.write_table(table.slice(FIRST_ROWS), max_chunksize=BATCH_ROWS)
