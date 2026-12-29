"""Isolated local saturation test. Supply a fresh, disposable database."""

import concurrent.futures
import http.client
import json
import os
import secrets
import signal
import socket
import subprocess
import tempfile
import time
from pathlib import Path

database = os.environ["TEST_DATABASE_URL"]
assert database.startswith("postgresql://postgres@127.0.0.1:") and database.endswith(
    "/pressure"
)
base = ("127.0.0.1", 18225)
keys = {user: secrets.token_hex(24) for user in ("alice", "bob")}
root = Path(tempfile.mkdtemp(dir="target")).resolve()
server = subprocess.Popen(
    ["taskset", "-c", "2,3", "target/release/trellis-runner"],
    env=dict(
        os.environ,
        RUNNER_BIND="127.0.0.1:18225",
        DATABASE_URL=database,
        RUNNER_ROOT=str(root),
        RUNNER_CATALOG=".lab/catalog.json",
        RUNNER_USERS=json.dumps(keys),
        RUNNER_LOCAL_PYTHON=str(Path("tests/writer.py").resolve()),
        RUNNER_DEMO="1",
        RUNNER_SLOTS="1",
        TOKIO_WORKER_THREADS="2",
    ),
    stdout=subprocess.DEVNULL,
)


def call(path, code=200, owner="alice", data=None):
    conn = http.client.HTTPConnection(*base, timeout=12)
    headers = {"Authorization": "Bearer " + keys[owner]}
    if data:
        headers["Idempotency-Key"] = secrets.token_hex(12)
    start = time.perf_counter()
    conn.request(
        "POST" if data else "GET",
        "/api/" + path,
        json.dumps(data) if data else None,
        headers=headers,
    )
    res = conn.getresponse()
    content = res.read()
    elapsed = (time.perf_counter() - start) * 1e3
    conn.close()
    assert res.status == code, (res.status, path, content[:100])
    if code == 429:
        assert res.getheader("Retry-After")
    return content, elapsed


def pss():
    return round(
        next(
            int(line.split()[1])
            for line in Path(f"/proc/{server.pid}/smaps_rollup")
            .read_text()
            .splitlines()
            if line.startswith("Pss:")
        )
        / 1024,
        1,
    )


def summary(times):
    ordered = sorted(times)
    return {
        p: round(ordered[int((len(times) - 1) * p / 100)], 2) for p in (50, 95, 99, 100)
    }


sockets = []
try:
    for _ in range(80):
        try:
            assert json.loads(call("runs")[0])["total_count"] == 0
            break
        except OSError:
            time.sleep(0.1)
    else:
        raise TimeoutError
    body = {"model_id": "inst_allocator"}
    rid = json.loads(call("runs", 202, data=body)[0])["id"]
    run = f"runs/{rid}"
    for _ in range(60):
        if json.loads(call(run)[0])["status"] == "Completed":
            break
        time.sleep(0.1)
    for path in (
        run,
        run + "/model",
        run + "/logs",
        run + "/manifest",
        run + "/files/snapshots/i/run.json",
    ):
        call(path)
        call(path, 404, owner="bob")
    assert json.loads(call("runs", owner="bob")[0])["total_count"] == 0
    print("Cross-principal isolation passed")
    url = run + "/files/results.bin"
    assert call(url)[0] == bytes(10 * 1024 * 1024)
    before = pss()
    for _ in range(32):
        sock = socket.socket()
        sock.settimeout(10)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        sock.connect(base)
        sock.sendall(
            f"GET /api/{url} HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer {keys['alice']}\r\n\r\n".encode()
        )
        assert sock.recv(128).startswith(b"HTTP/1.1 200")
        sockets.append(sock)
    call(url, 429)
    print(
        "32 stalled downloads, next throttled. Server PSS (MiB) before / during",
        before,
        pss(),
    )
    wait = {**body, "label": "wait"}
    first = json.loads(call("runs", 202, data=wait)[0])["id"]
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:

        def send(i):
            if i % 4:
                return "active", call(f"runs/{first}")[1]
            return "submit", call("runs", 202, data=wait)[1]

        samples = list(pool.map(send, range(63 * 4)))
    for key in ("active", "submit"):
        print(key, "ms", summary([t for k, t in samples if k == key]))
    call("runs", 429, data=wait)
    assert json.loads(call("runs")[0])["total_count"] == 65
    print("Admission cap passed. PSS (MiB) after burst", pss())
    for sock in sockets:
        sock.close()
    time.sleep(0.5)
    assert len(call(url)[0]) == 10 * 1024 * 1024
    print("Abandoned streams released capacity")
finally:
    for sock in sockets:
        sock.close()
    if server.poll() is None:
        server.send_signal(signal.SIGINT)
    server.wait(timeout=10)
