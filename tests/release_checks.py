"""Release checks end to end: who may see one, what the verdict waits for, and that a signed record stays as it was.

    python3 tests/release_checks.py [PORT]

It starts ui/e2e/serve.py with three users and a database of its own, and stops both at the end."""

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 18_830
USERS = {name: f"{name}-token-for-local-tests" for name in ("starter", "reviewer", "outsider")}
MODEL = "ins_new_money"


def call(user, path, data=None, status=200, key=None, raw=False):
    headers = {"Authorization": f"Bearer {USERS[user]}", "Content-Type": "application/json", "Idempotency-Key": key or uuid.uuid4().hex}
    body = None if data is None else json.dumps(data).encode()
    request = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/{path}", body, headers)
    try:
        response = urllib.request.urlopen(request, timeout=30)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        content = response.read()
        assert response.status == status, (user, path, response.status, status, content[:300])
        return content if raw else json.loads(content or b"null")


def finished(path, user="starter"):
    for _ in range(120):
        found = call(user, path)
        if found["status"] not in ("Queued", "Running"):
            return found
        time.sleep(0.5)
    raise TimeoutError(path)


def check_of(candidate):
    for _ in range(240):
        items = call("starter", "release-checks")["items"]
        if found := [one for one in items if one["candidate"]["version"] == candidate]:
            return finished(f"release-checks/{found[0]['id']}")
        time.sleep(0.5)
    raise TimeoutError(candidate)


def database(sql):
    """Straight to the database, past the API, as an operator with a psql prompt would go."""
    name = subprocess.check_output(["docker", "ps", "--quiet", "--filter", f"label=trellis-demo={PORT}"], text=True).strip()
    return subprocess.run(["docker", "exec", name, "psql", "-U", "postgres", "-v", "ON_ERROR_STOP=1", "-c", sql], capture_output=True, text=True, check=False)


def everything(check):
    """Each address of a check, and what a person might send it."""
    run = check["differences"][0]["run_id"]
    portfolio = check["differences"][0]["portfolio_id"]
    path = f"release-checks/{check['id']}"
    reads = [path, f"{path}/model", f"{path}/saved-runs/{run}", f"{path}/differences/{run}/{portfolio}", f"{path}/record"]
    writes = [
        (f"{path}/reviews", {"items": [{"run_id": run, "portfolio_id": portfolio}], "decision": "expected", "note": "x"}),
        (f"{path}/answers", {"check_id": "reach", "decision": "pass", "note": "x"}),
        (f"{path}/sign-off", {"note": "x"}),
        (f"{path}/trials", {"run_id": run, "portfolio_id": portfolio, "params": {}}),
    ]
    return reads, writes


def access(check):
    reads, writes = everything(check)
    for path in reads:
        call("outsider", path, status=404)
    for path, data in writes:
        call("outsider", path, data, status=404)
    assert call("outsider", "release-checks")["items"] == []
    # The reviewer reads the check, and still not the runs behind it or the Job's own files.
    for path in reads[:-1]:
        assert call("reviewer", path) == call("starter", path) or path == reads[0]
    run, own = check["saved_runs"][0]["run_id"], check["id"]
    for path in (f"runs/{run}", f"runs/{run}/portfolios", f"runs/{run}/snapshot", f"runs/{run}/manifest", f"runs/{own}/manifest",
                 f"runs/{own}/logs", f"runs/{own}/model", f"runs/{own}/files/release.json", f"runs/{own}/files/differences/{run}.json"):
        call("reviewer", path, status=404)
        call("outsider", path, status=404)
    assert call("reviewer", "runs")["total_count"] == 0
    # The person who started it reads along, and cannot review it.
    assert call("reviewer", reads[0])["can_review"] and not call("starter", reads[0])["can_review"]
    for path, data in writes[:3]:
        call("starter", path, data, status=403)


def starting(check):
    options = call("starter", f"release-checks/options?model_id={MODEL}")
    assert options["reviewers"] == ["reviewer"] and [one["version"] for one in options["candidates"]] == ["1.5.0-rc1", "1.5.0-rc2"]
    assert call("outsider", f"release-checks/options?model_id={MODEL}")["saved_runs"] == []
    ask = {"model_id": MODEL, "candidate": "1.5.0-rc1", "run_ids": [check["saved_runs"][0]["run_id"]], "reviewer": "reviewer"}
    call("outsider", "release-checks", ask, status=422)  # someone else's saved run
    call("starter", "release-checks", {**ask, "reviewer": "outsider"}, status=422)  # not one of the reviewers
    call("starter", "release-checks", {**ask, "candidate": "1.4.0"}, status=404)  # the live version is no candidate
    call("starter", "release-checks", {**ask, "run_ids": []}, status=422)
    call("starter", "release-checks", {**ask, "model_id": "muni_ladder"}, status=409)  # declares no checks
    key = uuid.uuid4().hex
    first = call("starter", "release-checks", ask, status=202, key=key)
    assert call("starter", "release-checks", ask, status=202, key=key) == first
    call("starter", "release-checks", {**ask, "run_ids": [check["saved_runs"][1]["run_id"]]}, status=409, key=key)
    call("starter", "runs", {"model_id": MODEL}, status=400, key="release:" + key)
    assert finished(f"release-checks/{first['id']}")["counts"]["results"] == 5


def faulty(check):
    """The first candidate fails a measured check, which no answer or mark can turn around."""
    path = f"release-checks/{check['id']}"
    counts = check["counts"]
    assert (counts["results"], counts["matched"], counts["changed"], counts["failed"]) == (25, 18, 7, 0), counts
    assert check["verdict"] == "not_ready"
    assert {one["id"]: one["status"] for one in check["checks"]}["newly_rejected"] == "fail"
    call("reviewer", f"{path}/answers", {"check_id": "newly_rejected", "decision": "pass", "note": "x"}, status=409)
    everything_expected(path, check)
    refused = call("reviewer", f"{path}/sign-off", {"note": "Ship it"}, status=409)
    assert "No insurer is newly rejected" in refused["detail"], refused
    call("starter", f"{path}/record", status=404)


def everything_expected(path, check):
    places = [{"run_id": one["run_id"], "portfolio_id": one["portfolio_id"]} for one in check["differences"]]
    found = call("reviewer", f"{path}/reviews", {"items": places, "decision": "expected", "note": "Fewer, larger purchases"})
    for one in found["checks"]:
        if one["asks"]:
            found = call("reviewer", f"{path}/answers", {"check_id": one["id"], "decision": "pass", "note": "Read and agreed"})
    return found


def signed(check):
    path = f"release-checks/{check['id']}"
    assert check["verdict"] == "needs_review"
    sign = {"note": "Ready for the next release window"}
    assert "7 differences not reviewed" in call("reviewer", f"{path}/sign-off", sign, status=409)["detail"]
    place = {"run_id": check["differences"][0]["run_id"], "portfolio_id": check["differences"][0]["portfolio_id"]}
    call("reviewer", f"{path}/reviews", {"items": [place], "decision": "expected", "note": "  "}, status=422)
    call("reviewer", f"{path}/reviews", {"items": [{**place, "portfolio_id": "nobody"}], "decision": "expected", "note": "x"}, status=404)

    trial = call("reviewer", f"{path}/trials", {**place, "params": {"max_naic2_pct": 0.2}}, status=202)["id"]
    tried = finished(f"{path}/trials/{trial}", "reviewer")
    assert tried["by"] == "reviewer" and tried["result"]["param_diffs"][0]["compare"] == 0.2
    call("outsider", f"{path}/trials/{trial}", status=404)
    call("reviewer", f"runs/{trial}/files/trial.json", status=404)
    bad = call("reviewer", f"{path}/trials", {**place, "params": {"max_naic2_pct": 7}}, status=202)["id"]
    assert finished(f"{path}/trials/{bad}", "reviewer")["error"]["fields"][0]["path"] == ["max_naic2_pct"]

    ready = everything_expected(path, check)
    assert ready["verdict"] == "ready" and ready["blockers"] == []
    marked = call("reviewer", f"{path}/reviews", {"items": [place], "decision": "problem", "note": "Not so sure"})
    assert marked["verdict"] == "not_ready"
    call("reviewer", f"{path}/sign-off", sign, status=409)
    call("reviewer", f"{path}/reviews", {"items": [place], "decision": "expected", "note": "Checked with the author"})
    done = call("reviewer", f"{path}/sign-off", sign)
    assert done["sign_off"]["signed_by"] == "reviewer" and not done["can_review"]

    text = call("starter", f"{path}/record", raw=True)
    record = json.loads(text)
    assert hashlib.sha256(text).hexdigest() == done["sign_off"]["sha256"]
    assert record["live"]["image"] != record["candidate"]["image"] and all("@sha256:" in record[side]["image"] for side in ("live", "candidate"))
    assert record["note"] == sign["note"] and record["tolerance"] == {"absolute": 1e-06, "relative": 1e-06}
    assert len(record["saved_runs"]) == 5 and all(one["snapshot_id"] for one in record["saved_runs"])
    assert len(record["differences"]) == 7 and all(one["review"]["note"] for one in record["differences"])
    assert {one["status"] for one in record["checks"]} == {"pass"}

    # Nothing changes it: not the API, and not the database.
    _, writes = everything(done)
    for where, data in writes:
        call("reviewer", where, data, status=409)
    for sql in (
        "UPDATE release_signoffs SET record='{}'",
        "DELETE FROM release_signoffs",
        "TRUNCATE release_signoffs",
        f"UPDATE release_reviews SET decision='problem' WHERE check_id={check['id']}",
        f"DELETE FROM release_answers WHERE check_id={check['id']}",
        f"INSERT INTO release_answers(check_id,rule_id,decision,note,by) VALUES({check['id']},'new','pass','x','x')",
        f"UPDATE release_checks SET candidate='1.4.0' WHERE run_id={check['id']}",
    ):
        refused = database(sql)
        assert refused.returncode and "cannot change" in refused.stderr, (sql, refused.stderr)
    assert call("starter", f"{path}/record", raw=True) == text


def main():
    env = {**os.environ, "DEMO_USERS": json.dumps(USERS), "DEMO_REVIEWERS": "reviewer"}
    server = subprocess.Popen([sys.executable, "ui/e2e/serve.py", str(PORT)], cwd=ROOT, env=env)
    try:
        for _ in range(480):
            assert server.poll() is None, "the demo server stopped"
            try:
                call("starter", "health")
                break
            except urllib.error.URLError:
                time.sleep(0.5)
        first, second = check_of("1.5.0-rc1"), check_of("1.5.0-rc2")
        access(first)
        starting(first)
        faulty(call("starter", f"release-checks/{first['id']}"))
        signed(second)
        print("Release checks passed")
    finally:
        server.send_signal(signal.SIGTERM)
        server.wait(timeout=30)


if __name__ == "__main__":
    main()
