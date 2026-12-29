"""Exercise the same contract on the local runner and a port-forwarded k3s lab."""

import argparse
import concurrent.futures
import json
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import pyarrow as pa

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("url", nargs="?", default="http://127.0.0.1:8821")
parser.add_argument("--token", type=Path)
parser.add_argument("--all", action="store_true")
args = parser.parse_args()
auth = (
    {"Authorization": "Bearer " + args.token.read_text().strip()} if args.token else {}
)


def call(path, data=None, key=None, status=200, binary=False, headers=None):
    sent = {
        "Content-Type": "application/json",
        **(auth if headers is None else headers),
    }
    if key:
        sent["Idempotency-Key"] = key
    if path.endswith("/cancel"):
        sent["X-Trellis-Request"] = "cancel"
    request = urllib.request.Request(
        args.url + "/api/" + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers=sent,
    )
    try:
        response = urllib.request.urlopen(request, timeout=130)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        body = response.read()
        assert response.status == status, (path, response.status, status, body[:250])
        if binary or status >= 400:
            return body
        return json.loads(body)


def submit(model, **options):
    return call("runs", dict(model_id=model, **options), uuid.uuid4().hex, 202)["id"]


def wait(run, kind="runs"):
    for _ in range(180):
        current = call(f"{kind}/{run}")
        if current["finished_at"]:
            print(
                run,
                current["model_id"],
                current["status"],
                current["message"],
                flush=True,
            )
            return current
        time.sleep(0.5)
    raise TimeoutError(f"run {run}")


def inspect(run):
    item = wait(run)
    path = f"runs/{run}"
    assert item["has_results"] and item["status"] in (
        "Completed",
        "Partial",
        "Rejected",
    ), item
    model = call(path + "/model")
    assert model["view_spec"]["model_id"] == item["model_id"]
    files = call(path + "/manifest")["files"]
    name = "snapshots/" + item["snapshot_id"] + "/run.json"
    assert len(call(path + "/files/" + name, binary=True)) == files[name]
    for dataset in item["available_datasets"]:
        name = "analysis/" + dataset["name"]
        data = call(path + "/" + name, binary=True)
        assert len(data) == files[name]
        assert pa.ipc.open_stream(data).read_all().num_rows == dataset["row_count"]
    call(path + "/analysis/unknown", status=404)
    call(path + "/files/request.json", status=404)
    first = call(path + "/logs?cursor=0&limit=1")
    assert first["items"][0]["event"] == "validating" and first["cursor"] == 1
    assert call(path + "/logs")["items"][-1]["event"] == "finished"
    return item


if args.token:
    call("health", headers={}, status=401)
    call("models", headers={"Authorization": "Bearer invalid"}, status=401)
assert call("health")["model_count"] == 10
models = call("models")
name = "inst_allocator"
call("runs", {"model_id": name}, status=400)
call("runs", {"model_id": name, "image": "ignored"}, uuid.uuid4().hex, 422)
call("runs", {"model_id": name, "portfolios": ["unknown"]}, uuid.uuid4().hex, 422)
key = uuid.uuid4().hex
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    ids = list(
        pool.map(lambda _: call("runs", {"model_id": name}, key, 202)["id"], range(8))
    )
assert len(set(ids)) == 1
call("runs", {"model_id": "taxable_cash"}, key, 409)
original = inspect(ids[0])
bad = wait(submit("muni_ladder", params={"bonds_per_rung": 1.0}))
assert (
    bad["error"]["code"] == "invalid_params"
    and not bad["error"]["retryable"]
    and not bad["has_results"]
)
assert bad["error"]["fields"][0]["path"] == ["bonds_per_rung"]
replay = inspect(
    submit(name, replay_from_run_id=ids[0], params={"allocation_policy": "pooled"})
)
assert (
    replay["params"]["allocation_policy"] == "pooled"
    and original["snapshot_id"] != replay["snapshot_id"]
)
# No read triggers execution. The first POST prepares the immutable comparison.
pair = f"base_run_id={original['id']}&compare_run_id={replay['id']}"
call("diffs?" + pair, status=404)
diff = call(f"diffs?{pair}&limit=1", {})
assert diff["base_run"]["id"] == original["id"]
assert diff == call(f"diffs?{pair}&limit=1")
for kind in ("trades", "breakdown"):
    data = call(f"diffs/analysis?{pair}&kind={kind}", binary=True)
    assert pa.ipc.open_stream(data).read_all().num_columns
path = f"runs/{original['id']}"
assert call(path + "/snapshot")["run"]["snapshot_id"] == original["snapshot_id"]
assert call(path + "/portfolios?limit=1")["filtered_count"] == original["portfolio_count"]
assert call(path + "/state-before/SHORT-DUR")["resources"]
csv = call(path + "/proposals.csv", binary=True)
assert csv.startswith(b"portfolio_id,") and b"expected_return" in csv.splitlines()[0]
row = call(path + "/proposals?limit=1")["items"][0]
fields = ("portfolio_id", "proposal_id", "side", "face_usd", "limit_price")
ticket_data = {k: row[k] for k in fields}
batch = {"run_id": original["id"], "tickets": [ticket_data], "idempotency_key": uuid.uuid4().hex}
receipt = call("orders", batch, status=201)
assert not receipt["idempotent_replay"]
assert call("orders", batch, status=201) == {**receipt, "idempotent_replay": True}
assert call(path)["active_order_count"] == 1
call("orders", {**batch, "idempotency_key": uuid.uuid4().hex}, status=409)
ordered = call(path + "/proposals?order_state=ordered")
assert ordered["filtered_count"] == 1
assert ordered["items"][0]["active_order_id"] == receipt["order_ids"][0]
call("orders/cancel-batch", {"order_ids": [*receipt["order_ids"], 900000000]}, status=409)
assert call(f"orders?run_id={original['id']}")["active_count"] == 1
assert call("orders/cancel-batch", {"order_ids": receipt["order_ids"]})["cancelled_count"] == 1
assert call(path)["active_order_count"] == 0
assert call(path + "/proposals?order_state=ordered")["filtered_count"] == 0
sweep = {"mode": "presets", "base_run_id": ids[0], "preset_ids": ["default", "pooled"]}
call("sweeps", dict(sweep, preset_ids=["default"] * 16), uuid.uuid4().hex, 422)
ticket = call("sweeps", sweep, uuid.uuid4().hex, 202)
solved = wait(ticket["id"], "sweeps")
assert (
    solved["status"] == "Completed"
    and len(solved["points"]) == 2
    and solved["points"][0]["accepted_count"] == 4
), solved
assert call(f"sweeps?base_run_id={ids[0]}")["filtered_count"] == 1
call(f"runs/{ticket['id']}", status=404)
call(f"sweeps/{ids[0]}", status=404)
victim = submit("muni_ladder")
call(f"runs/{victim}/cancel", {}, status=202)
assert wait(victim)["status"] == "Cancelled"
assert call("runs?model_id=inst_allocator&limit=1")["filtered_count"] >= 2
if args.all:
    for model in models:
        if model["model_id"] != name:
            inspect(submit(model["model_id"]))
    assert inspect(submit(name, preset_id="scarce"))["status"] == "Partial"
print("Smoke checks passed", flush=True)
