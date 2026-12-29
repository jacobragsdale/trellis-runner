"""Compare real Studio, prebuilt FastAPI responses and the release runner using one synthetic run."""

import argparse
import json
import os
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("run_id", type=int)
parser.add_argument("--seconds", default=4, type=float)
parser.add_argument("--rounds", default=3, type=int)
parser.add_argument("--output", default="target/results.json")
args = parser.parse_args()
work = Path(tempfile.mkdtemp(dir="target")).resolve()
prefix = f"/api/runs/{args.run_id}"
paths = {
    "status": prefix,
    "logs": prefix + "/logs",
    "arrow": prefix + "/analysis/proposals",
}
runner = int(Path("target/server.pid").read_text())
env = dict(os.environ, BENCH_DATA=str(work))


def get(port, path):
    with urllib.request.urlopen(
        f"http://127.0.0.1:{port}{path}", timeout=20
    ) as response:
        return response.read()


for key, path in paths.items():
    (work / key).write_bytes(get(8821, path))
run = json.loads((work / "status").read_bytes())
assert run["model_id"] == "muni_ladder" and run["portfolio_count"] == 1000
(snapshots,) = list(
    Path(os.environ["RUNNER_ROOT"]).glob("*/local/snapshots/" + run["snapshot_id"])
)
# Studio checks the original Python module path when opening a run. Adapt
# only that name in the benchmark copy. Keep all input and result bytes intact.
legacy = work / "snapshots" / run["snapshot_id"]
shutil.copytree(snapshots, legacy)
manifest = legacy / "run.json"
metadata = json.loads(manifest.read_bytes())
if metadata["model"]["module"] == "trellis_examples.models.muni_ladder.model":
    metadata["model"]["module"] = "trellis_studio.models.muni_ladder.model"
    manifest.write_text(json.dumps(metadata))



def sample(pid):
    todo = [pid]
    cpu = pss = 0
    for i in todo:
        root = Path(f"/proc/{i}")
        todo.extend(map(int, (root / f"task/{i}/children").read_text().split()))
        fields = (root / "stat").read_text().split()
        cpu += int(fields[13]) + int(fields[14])
        pss += next(
            int(line.split()[1])
            for line in (root / "smaps_rollup").read_text().splitlines()
            if line.startswith("Pss:")
        )
    return cpu / os.sysconf("SC_CLK_TCK"), pss / 1024


def load(port, name, seconds, rate=0):
    target = work / ("studio-status" if port == 18222 and name == "status" else name)
    cmd = [
        "taskset",
        "-c",
        "4-7",
        "target/load",
        str(port),
        paths[name],
        str(target),
        "6" if name == "arrow" else "16",
        str(seconds),
        str(rate),
    ]
    return json.loads(subprocess.check_output(cmd))


results = []
children = []
try:
    servers = {"rust": (8821, runner)}
    for server, port in [("prepared", 18223), ("studio", 18222)]:
        child = subprocess.Popen(
            [
                "taskset",
                "-c",
                "2,3",
                sys.executable,
                "-m",
                "uvicorn",
                "reference:app",
                "--app-dir",
                "bench",
                "--port",
                str(port),
                "--workers",
                "2",
                "--loop",
                "uvloop",
                "--http",
                "httptools",
                "--no-access-log",
                "--log-level",
                "warning",
            ],
            env={**env, "BENCH_SERVER": server},
            start_new_session=True,
        )
        children.append(child)
        servers[server] = port, child.pid
        for i in range(100):
            try:
                status = get(port, prefix)
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError(server)
        if server == "studio":
            native = json.loads(status)
            assert all(
                native[k] == run[k]
                for k in (
                    "id",
                    "snapshot_id",
                    "proposal_count",
                    "kpis",
                    "available_datasets",
                )
            )
            (work / "studio-status").write_bytes(status)
        assert get(port, paths["arrow"]) == (work / "arrow").read_bytes()
    for name, rate in [("status", 400), ("status", 0), ("arrow", 0), ("logs", 0)]:
        order = [key for key in servers if key != "studio" or name != "logs"]
        for key in order:
            load(servers[key][0], name, 0.6)
        for rep in range(args.rounds):
            for key in order:
                port, pid = servers[key]
                before, mb = sample(pid)
                row = load(port, name, args.seconds, rate)
                after, mb2 = sample(pid)
                row.update(
                    server=key,
                    case=name,
                    rate=rate,
                    trial=rep + 1,
                    pss_mib=round(max(mb, mb2), 1),
                    cpu_us=round((after - before) * 1e6 / row["n"], 2),
                    cpu_cores=round((after - before) / row["seconds"], 3),
                )
                results.append(row)
                print(
                    key,
                    name,
                    rate,
                    row["rps"],
                    row["p99_ms"],
                    row["cpu_us"],
                    flush=True,
                )
                Path(args.output).write_text(json.dumps(results, indent=2) + "\n")
            order = order[1:] + order[:1]
        for key in order:
            group = [
                row
                for row in results
                if row["server"] == key and row["case"] == name and row["rate"] == rate
            ]
            print(
                "median",
                key,
                name,
                rate,
                {
                    k: statistics.median(r[k] for r in group)
                    for k in ("rps", "p50_ms", "p95_ms", "p99_ms", "cpu_us", "pss_mib")
                },
                flush=True,
            )
finally:
    for child in children:
        os.killpg(child.pid, signal.SIGTERM)
        child.wait(timeout=12)
