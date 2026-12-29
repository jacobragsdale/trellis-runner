"""Build and exercise the release server against a private temporary database."""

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

ROOT = Path(__file__).resolve().parents[2]
PYTHON = ROOT / ".venv/bin/python"
PORT = int(sys.argv[1])
URL = f"http://127.0.0.1:{PORT}/api/"
os.chdir(ROOT)
os.environ.update(RAYON_NUM_THREADS="2", CARGO_BUILD_JOBS="3", OPENBLAS_NUM_THREADS="1")
subprocess.run(["cargo", "build", "--release", "--locked"], check=True)


def stop(*_args):
    raise KeyboardInterrupt


def seed():
    for _ in range(150):
        try:
            with urlopen(URL + "models", timeout=1) as response:
                models = json.load(response)
            break
        except URLError:
            time.sleep(0.2)
    else:
        raise RuntimeError("Runner did not start")
    for model in models:
        name = model["model_id"]
        presets = {"muni_ladder": ["high_quality"], "inst_allocator": ["pooled"]}.get(name, [])
        for preset in [*presets, "default"]:
            payload = json.dumps({"model_id": name, "preset_id": preset}).encode()
            headers = {"Content-Type": "application/json", "Idempotency-Key": name + preset}
            with urlopen(Request(URL + "runs", payload, headers)) as response:
                assert response.status == 202


with tempfile.TemporaryDirectory(dir=ROOT / "target", prefix="browser-") as folder:
    ui = Path(folder) / "ui"
    subprocess.run(["npx", "vp", "build", "--outDir", ui], cwd="ui", check=True)
    catalog = Path(folder) / "catalog.json"
    subprocess.run([PYTHON, "-m", "trellis_worker", "--export", catalog], check=True)
    container = subprocess.check_output([
        "docker", "run", "--detach", "--publish", "127.0.0.1::5432", "--memory=512m", "--cpus=2",
        "--env", "POSTGRES_HOST_AUTH_METHOD=trust", "postgres:16-alpine",
    ], text=True).strip()
    try:
        signal.signal(signal.SIGTERM, stop)
        address = subprocess.check_output(["docker", "port", container, "5432"], text=True).strip()
        for _ in range(60):
            if not subprocess.call(["docker", "exec", container, "pg_isready", "-U", "postgres"], stdout=subprocess.DEVNULL):
                break
            time.sleep(0.4)
        env = dict(os.environ, RUNNER_BIND=f"127.0.0.1:{PORT}", RUNNER_ROOT=folder, RUNNER_DEMO="1",
                   RUNNER_LOCAL_PYTHON=str(PYTHON), RUNNER_UI=str(ui), RUNNER_CATALOG=str(catalog),
                   DATABASE_URL=f"postgresql://postgres@{address}/postgres", RUNNER_SLOTS="1", TOKIO_WORKER_THREADS="2")
        env.pop("RUNNER_USERS", None)
        # The browser waits for all seed receipts before checking active workers.
        with (Path(folder) / "server.log").open("w") as log:
            server = subprocess.Popen(["target/release/trellis-runner"], env=env, stdout=log, stderr=log)
            try:
                seed()
                if server.wait():
                    raise RuntimeError("Runner stopped unexpectedly")
            finally:
                server.terminate()
                server.wait(timeout=12)
    except KeyboardInterrupt:
        pass
    finally:
        subprocess.run(["docker", "rm", "--force", "--volumes", container], check=True)
