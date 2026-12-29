"""Exclusive test for scripts/lab.sh. Scales ONLY the trellis-smoke pilot deployment."""

import concurrent.futures
import json
import subprocess
import time
import urllib.request
import uuid
from contextlib import contextmanager
from pathlib import Path

token = Path(".lab/token").read_text().strip()
kubectl = ["kubectl", "-n", "trellis-smoke"]


def kube(*args):
    return subprocess.check_output([*kubectl, *args], text=True).strip()


def eventually(probe, seconds=120):
    for _ in range(seconds * 4):
        try:
            result = probe()
            if result:
                return result
        except OSError:
            pass
        time.sleep(0.25)
    raise TimeoutError(probe)


key = uuid.uuid4().hex


def call(port, path, data=None):
    headers = {
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json",
        "Idempotency-Key": key,
    }
    with urllib.request.urlopen(
        urllib.request.Request(
            f"http://127.0.0.1:{port}/api/{path}",
            headers=headers,
            data=json.dumps(data).encode() if data else None,
        ),
        timeout=5,
    ) as response:
        return json.load(response)


@contextmanager
def forward(pod, port):
    with subprocess.Popen(
        [*kubectl, "port-forward", pod, f"{port}:8821"], stdout=subprocess.DEVNULL
    ) as proc:
        try:
            eventually(lambda: call(port, "health"), 15)
            yield
        finally:
            proc.terminate()


def replicas(n):
    kube("scale", "deployment/trellis-runner", "--replicas=" + str(n))
    kube("rollout", "status", "deployment/trellis-runner", "--timeout=90s")


def pods():
    return kube("get", "pod", "-l", "app=trellis-runner", "-o", "name").splitlines()


def jobs(attempt):
    return json.loads(
        kube("get", "jobs", "-l", "trellis-attempt=" + attempt, "-o", "json")
    )["items"]


if __name__ == "__main__":
    assert len(pods()) == 1
    req = {"model_id": "muni_ladder"}
    with forward(pods()[0], 19823):
        assert call(19823, "health")["active_jobs"] == 0
        run = "runs/" + str(call(19823, "runs", req)["id"])
        attempt = call(19823, run + "/logs")["attempt"]
        (original,) = eventually(lambda: jobs(attempt))
        uid = original["metadata"]["uid"]
        assert not original.get("status", {}).get("completionTime")
    try:
        replicas(0)
        eventually(lambda: not pods())
        print("Runner down with an accepted Job", run, flush=True)
        kube("wait", "--for=condition=Complete", "job/tr-" + attempt, "--timeout=100s")
        replicas(2)
        first, second = pods()
        with forward(first, 19823), forward(second, 19824):
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                ids = list(
                    pool.map(
                        lambda i: call(19823 + i % 2, "runs", req)["id"], range(12)
                    )
                )
            assert set(ids) == {int(run.split("/")[1])}
            eventually(lambda: call(19824, run)["status"] == "Completed")
            (finished,) = jobs(attempt)
            assert finished["metadata"]["uid"] == uid
            assert call(19823, run)["snapshot_id"] == call(19824, run)["snapshot_id"]
            kube("delete", "job/tr-" + attempt, "--cascade=foreground", "--timeout=90s")
            assert call(19824, run + "/logs")["items"][-1]["event"] == "finished"
            print(
                "Two replicas recovered one Job, 12 retries gave the same ID, logs survived Job deletion"
            )
    finally:
        replicas(1)
