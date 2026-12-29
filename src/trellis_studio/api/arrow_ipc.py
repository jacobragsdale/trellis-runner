"""An Arrow table as the stream Parallax reads: a small first batch, so rows show early, whole dictionaries, and its
`basis.format` metadata as it came. A response made from the whole buffer has a `Content-Length`, by which the page says
how much has loaded."""

from typing import cast

import pyarrow as pa
from fastapi import Response

MEDIA_TYPE = "application/vnd.apache.arrow.stream"
FIRST_ROWS = 2_048
BATCH_ROWS = 65_536


def arrow_bytes(table: pa.Table) -> bytes:
    """`table` as an Arrow IPC stream. Dictionaries are unified first, so a batch never replaces another's."""
    sink = pa.BufferOutputStream()
    write_arrow(table, sink)
    return cast("bytes", sink.getvalue().to_pybytes())


def write_arrow(table: pa.Table, sink: pa.NativeFile) -> None:
    """Keep one IPC format for HTTP buffers and batch output written directly to disk."""
    table = table.unify_dictionaries()
    with pa.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table.slice(0, FIRST_ROWS))
        writer.write_table(table.slice(FIRST_ROWS), max_chunksize=BATCH_ROWS)


class ArrowResponse(Response):
    """An Arrow IPC stream, sent with its length."""

    media_type = MEDIA_TYPE


ARROW_ANSWER: dict[int | str, dict[str, object]] = {200: {"description": "An Arrow IPC stream", "content": {MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}}}}
"""The success a route that streams Arrow declares."""
