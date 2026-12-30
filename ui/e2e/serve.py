"""Build and exercise the release server against a private temporary database.

    python3 ui/e2e/serve.py 8821

DEMO_USERS and DEMO_REVIEWERS turn sign-in on, as tests/release_checks.py does. Without them everyone is `demo`."""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "examples/candidates"))
from stage import stage  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
PYTHON = ROOT / ".venv/bin/python"
PORT = int(sys.argv[1])
URL = f"http://127.0.0.1:{PORT}/api/"
os.chdir(ROOT)
os.environ.update(RAYON_NUM_THREADS="2", CARGO_BUILD_JOBS="3", OPENBLAS_NUM_THREADS="1")
subprocess.run(["cargo", "build", "--release", "--locked"], check=True)
USERS = json.loads(os.environ.get("DEMO_USERS", "{}"))
# The live release, and two candidates of one model. The first has a deliberate fault, and the second corrects it.
RELEASES = {"1.4.0": None, "1.5.0-rc1": "large-inflows-rc1.patch", "1.5.0-rc2": "large-inflows-rc2.patch"}
CHECKED = "ins_new_money"


def stop(*_args):
    raise KeyboardInterrupt


def call(path, data=None, key=None):
    headers = {"Content-Type": "application/json"}
    if USERS:
        headers["Authorization"] = "Bearer " + next(iter(USERS.values()))
    if key:
        headers["Idempotency-Key"] = key
    with urlopen(Request(URL + path, None if data is None else json.dumps(data).encode(), headers), timeout=5) as response:
        return json.load(response)


def seed(server, days):
    for _ in range(150):
        try:
            models = call("models")
            break
        except URLError:
            if server.poll() is not None:
                raise RuntimeError("Runner stopped before it was ready") from None
            time.sleep(0.2)
    else:
        raise RuntimeError("Runner did not start")
    # Earlier days first, so that the model's latest run is of its latest day. The checks go ahead of the large books.
    saved = [call("runs", {"model_id": CHECKED, "as_of_date": day, "label": f"Daily run {day}"}, day)["id"] for day in days[:-1]]
    saved.append(call("runs", {"model_id": CHECKED, "preset_id": "default"}, CHECKED + "default")["id"])
    while any(call(f"runs/{run}")["finished_at"] is None for run in saved):
        time.sleep(0.2)
    reviewer = os.environ.get("DEMO_REVIEWERS", "demo").split(",")[0]
    for candidate in list(RELEASES)[1:]:
        call("release-checks", {"model_id": CHECKED, "candidate": candidate, "run_ids": saved, "reviewer": reviewer}, candidate)
    for name in (model["model_id"] for model in models if not USERS and model["model_id"] != CHECKED):
        for preset in [*{"muni_ladder": ["high_quality"], "inst_allocator": ["pooled"]}.get(name, []), "default"]:
            call("runs", {"model_id": name, "preset_id": preset}, name + preset)
    print(f"Ready at http://127.0.0.1:{PORT}. Open Release checks to review two candidates.", flush=True)


with tempfile.TemporaryDirectory(dir=ROOT / "target", prefix="browser-") as folder:
    ui = Path(folder) / "ui"
    building = subprocess.Popen(["npx", "vp", "build", "--outDir", ui], cwd="ui")
    catalogs, code = [], {}
    for version, patch in RELEASES.items():
        source, catalog = Path(folder) / f"models-{version}", Path(folder) / f"catalog-{version}.json"
        image = stage(source, patch)
        subprocess.run([PYTHON, "-B", "-m", "trellis_worker", "--export", catalog, "--version", version, "--image", image],
                       env={**os.environ, "PYTHONPATH": str(source)}, check=True)
        catalogs.append(str(catalog))
        code[image] = str(source)
    if building.wait():
        raise SystemExit("The UI did not build")
    container = subprocess.check_output([
        "docker", "run", "--detach", "--label", f"trellis-demo={PORT}", "--publish", "127.0.0.1::5432", "--memory=512m", "--cpus=2",
        "--env", "POSTGRES_HOST_AUTH_METHOD=trust", "postgres:16-alpine",
    ], text=True).strip()
    try:
        signal.signal(signal.SIGTERM, stop)
        address = subprocess.check_output(["docker", "port", container, "5432"], text=True).strip()
        # Over TCP: while it sets itself up, PostgreSQL answers on its socket alone, and then restarts.
        for _ in range(60):
            if not subprocess.call(["docker", "exec", container, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"], stdout=subprocess.DEVNULL):
                break
            time.sleep(0.4)
        env = dict(os.environ, RUNNER_BIND=f"127.0.0.1:{PORT}", RUNNER_ROOT=folder, RUNNER_DEMO="1",
                   RUNNER_LOCAL_PYTHON=str(PYTHON), RUNNER_UI=str(ui), RUNNER_CATALOG=catalogs[0],
                   RUNNER_CANDIDATES=",".join(catalogs[1:]), RUNNER_LOCAL_CODE=json.dumps(code),
                   DATABASE_URL=f"postgresql://postgres@{address}/postgres", RUNNER_SLOTS="1", TOKIO_WORKER_THREADS="2")
        env.pop("RUNNER_USERS", None)
        if USERS:
            env.update(RUNNER_USERS=json.dumps(USERS), RUNNER_REVIEWERS=os.environ["DEMO_REVIEWERS"])
        # The browser waits for all seed receipts before checking active workers.
        with (Path(folder) / "server.log").open("w") as log:
            server = subprocess.Popen(["target/release/trellis-runner"], env=env, stdout=log, stderr=log)
            try:
                seed(server, json.loads(Path(catalogs[0]).read_text())["models"][CHECKED]["days"])
                if server.wait():
                    raise RuntimeError("Runner stopped unexpectedly")
            except RuntimeError:
                print((Path(folder) / "server.log").read_text()[-4000:], file=sys.stderr)
                raise
            finally:
                server.terminate()
                server.wait(timeout=12)
    except KeyboardInterrupt:
        pass
    finally:
        subprocess.run(["docker", "rm", "--force", "--volumes", container], check=True)
