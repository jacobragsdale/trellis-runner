#!/usr/bin/python3
"""Local pressure test worker. No model dependencies. Simulate a file and a stalled solver."""

import json
import os
import time
from pathlib import Path

root = Path(os.environ["JOB_DIR"])
req = json.loads((root / "request.json").read_text())
if req["request"].get("label") == "wait":
    time.sleep(120)
output = root / os.environ["POD_UID"]
file = output / "snapshots/i/run.json"
file.parent.mkdir(parents=True)
file.write_bytes(b"{}")
large = output / "results.bin"
large.write_bytes(bytes(10 * 1024 * 1024))
(output / "events.ndjson").write_text('{"event":"finished"}\n')
doc = {k: req[k] for k in ("contract", "id", "release", "attempt")}
doc.update(
    status="Completed",
    snapshot_id="i",
    details={"available_datasets": []},
    files={"snapshots/i/run.json": 2, "results.bin": large.stat().st_size},
)
(output / "outcome.json").write_text(json.dumps(doc))
