# Trellis read performance

These measurements predate the repository consolidation. The script
`scripts/benchmark-env.sh` builds the retired Python API from the imported
parent commit `47ebb56` in a separate virtual environment. Use a full clone.
The driver maps the renamed Python model module in a private copy of the
snapshot manifest for the old registry. All saved data and results are unchanged.
A short rerun on the consolidated runner verified the status and Arrow responses
against the archived Python server. The current runner has additional report
and paper-order paths. Benchmark the current build with representative data
before projecting capacity.


Measured 2026-12-29 on Linux, Ryzen 7 8745HS. The biggest improvement came from
removing model and database work from repeated reads. For a completed status,
Rust sustained **5.2 times** the requests per second of an optimized Python endpoint
serving the same prepared bytes. For the 1.32 MB Arrow stream the gain was **1.39
times**. Large transfers spend more of their time moving bytes.

## Polling at 400 requests per second

All three servers met the offered rate. The same synthetic run was complete
before the test. The numbers below describe a hot record.

| Server | p50 ms | p95 ms | p99 ms | CPU cores | Process PSS MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Studio preview | 1.025 | 1.495 | 2.055 | 0.380 | 388.2 |
| FastAPI prepared bytes | 0.407 | 0.600 | 1.292 | 0.135 | 102.3 |
| Rust runner | 0.210 | 0.387 | 0.614 | 0.038 | 20.2 |

## Saturation with HTTP keepalive

Each row uses a separate workload. Rates are medians of three four-second
trials. See [all 33 trials](results.json) for variability, including the slower
prepared-log trial. CPU is server process time per completed request.

| Read | Server | Requests/s | p95 ms | p99 ms | CPU µs/request |
| --- | --- | ---: | ---: | ---: | ---: |
| Completed status | Studio preview | 3,349 | 6.924 | 8.400 | 596.5 |
| Completed status | FastAPI prepared | 36,778 | 0.707 | 0.875 | 54.2 |
| Completed status | Rust | 192,274 | 0.127 | 0.153 | 10.2 |
| Proposals Arrow IPC | Studio preview | 2,427 | 3.304 | 4.190 | 818.5 |
| Proposals Arrow IPC | FastAPI prepared | 7,314 | 1.247 | 1.528 | 262.7 |
| Proposals Arrow IPC | Rust | 10,174 | 0.895 | 1.024 | 195.8 |
| Completed log tail | FastAPI prepared | 39,694 | 0.776 | 0.819 | 50.1 |
| Completed log tail | Rust | 177,387 | 0.131 | 0.150 | 11.1 |

## What the comparison measures

- The runner used a release build, two Tokio workers, the dispatcher and local
  PostgreSQL. Cached terminal reads bypass SQL after authorization. The benchmark
  used the loopback demo principal. Each Python server used two Uvicorn workers,
  uvloop and httptools. CPU affinity was 2 and 3 for each server, 4 through 7
  for the load generator. Python 3.14.7, FastAPI 0.168.4, Uvicorn 0.58.0,
  uvloop 0.24.0, httptools 0.9.0 and rustc 1.100.1.
- Each Studio worker ran the real read routes on a separate read-only workload
  with an isolated SQLite index and the same saved 1,000-portfolio municipal
  ladder snapshot. The benchmark did not run Studio's in-process queue across
  workers. Studio serializes its status through its own schema. Its native response
  was checked for the same run, snapshot, counts, KPIs and dataset index.
  The preview has no comparable structured run log route.
- The prepared FastAPI control serves in-memory bytes. The status (5,424 bytes),
  log tail (24,242 bytes) and proposals (1,317,864 bytes) match the Rust payloads
  exactly. The original Studio Arrow response also matched byte for byte.
  The driver checked status, length and every response byte. Each connection
  kept one outstanding GET. There were 16 sockets for status and logs, six
  for Arrow. The fixed-rate test includes time waiting for the scheduled send.
  Each case received a warm-up, then trial order rotated among servers.
- Process PSS is the sum of proportional memory across each server's process
  tree, sampled before and after a trial. It excludes separate database processes,
  kernel socket buffers, load generation and model Jobs. CPU excludes those too.
  These samples do not give peak memory under a production working set.
- Throughput is measured over loopback, with warm caches and no TLS, ingress,
  remote storage or AKS scheduling. 10,174 streams/s corresponds to roughly
  13.4 GB/s of local traffic. A network or storage link can limit the real
  service much sooner. This is a read-path comparison. It says nothing about
  speeding up a Python solver or a numerical workload.

## Burst and backpressure

A separate authenticated Rust test used a disposable PostgreSQL database and a
synthetic file writer in place of a solver. It verified that a second principal
could not read cached metadata, file contents or logs. With 32 clients holding
10 MiB transfers open, another download got 429 and Retry-After. PSS sampled
before and during was 16.4 and 39.5 MiB. Then 16 client threads interleaved
63 durable submissions with 189 uncached active status reads on fresh HTTP
connections. One Job was deliberately stalled.

| Operation | p50 ms | p95 ms | p99 ms |
| --- | ---: | ---: | ---: |
| Active status | 0.38 | 5.38 | 6.89 |
| Durable submission | 14.35 | 36.52 | 37.76 |

The 65th outstanding request from the owner was throttled. After clients
disconnected a full download succeeded. This is one local burst. Studio
validates before admission and has a different in-process queue. There is
no equivalent Python durable submission measurement here.

## Reproduce

Use the runner directory on an otherwise idle Linux host. Set up the Studio
virtual environment. Use a dedicated, empty local PostgreSQL database called
`trellis` and a second called `pressure`. The example assumes a disposable
loopback-only PostgreSQL instance on port 19546. Adjust CPU affinity for the host.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export RUNNER_DEMO=1 TOKIO_WORKER_THREADS=2
export RUNNER_LOCAL_PYTHON="$PWD/.venv/bin/python"
export RUNNER_CATALOG="$PWD/.lab/catalog.json" RUNNER_ROOT="$PWD/.lab/state"
export DATABASE_URL=postgresql://postgres@127.0.0.1:19546/trellis
mkdir -p .lab target
"$RUNNER_LOCAL_PYTHON" -m trellis_worker --export "$RUNNER_CATALOG"
CARGO_BUILD_JOBS=3 cargo build --release --locked
rustc --edition 2024 -O bench/load.rs -o target/load
scripts/benchmark-env.sh
taskset -c 2,3 target/release/trellis-runner >target/server.log 2>&1 &
echo $! >target/server.pid
curl --retry 5 --retry-connrefused -sSf http://127.0.0.1:8821/api/health
rid=$(curl -sSf -H 'Idempotency-Key: benchmark' -H 'Content-Type: application/json' \
  -d '{"model_id":"muni_ladder"}' http://127.0.0.1:8821/api/runs | jq -r .id)
while curl -sSf "http://127.0.0.1:8821/api/runs/$rid" | jq -e '.finished_at == null' >/dev/null
do
  sleep 1
done
target/bench-env/bin/python bench/run.py "$rid"
kill -INT "$(cat target/server.pid)"
TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:19546/pressure python3 bench/pressure.py
```

The pressure test expects an unused database, writes test rows and deliberately
leaves pending work in that disposable database. Run it only against fresh
scratch storage. The read benchmark writes `target/results.json`.
