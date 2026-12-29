"""Serving controls for the read-only benchmark. Each worker gets its own SQLite DB."""

import json
import os
import sqlite3
import tempfile
from pathlib import Path

from fastapi import FastAPI, Response

work = Path(os.environ["BENCH_DATA"])
run = json.loads((work / "status").read_bytes())
if os.environ["BENCH_SERVER"] == "studio":
    from trellis_studio.api.app import create_app
    from trellis_studio.api.db import Database

    directory = Path(tempfile.mkdtemp(dir=work))
    (directory / "snapshots").symlink_to(work / "snapshots", target_is_directory=True)
    db = directory / "studio.db"
    Database(db).create()
    with sqlite3.connect(db) as connection:
        columns = {r[1] for r in connection.execute("PRAGMA table_info(runs)")}
        row = {key: val for key, val in run.items() if key in columns}
        for key in ("kpis", "params"):
            row[key] = json.dumps(row[key])
        row["results"] = json.dumps(
            {
                k: run[k]
                for k in (
                    "compliance_summary",
                    "plan",
                    "available_datasets",
                    "top_rejection_reasons",
                )
            }
        )
        connection.execute(
            f"INSERT INTO runs ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
            list(row.values()),
        )
    app = create_app(directory, seed=False)
else:
    # Best case for Python. No deserialization, disk or SQL in the serving path.
    app = FastAPI()
    body, logs, arrow = (
        (work / name).read_bytes() for name in ("status", "logs", "arrow")
    )

    @app.get("/api/runs/{run_id}")
    async def status(run_id: int):
        return Response(body, media_type="application/json")

    @app.get("/api/runs/{run_id}/logs")
    async def events(run_id: int):
        return Response(logs, media_type="application/json")

    @app.get("/api/runs/{run_id}/analysis/{dataset}")
    async def result(run_id: int, dataset: str):
        return Response(arrow, media_type="application/vnd.apache.arrow.stream")
