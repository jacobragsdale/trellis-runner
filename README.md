# Trellis Runner

One Rust service serves Studio and schedules Python model Jobs directly on Kubernetes.
PostgreSQL records requests and leases. A shared filesystem holds requests, logs,
native snapshots and prepared Arrow IPC streams. Each model release supplies the
presentation and computes the analytics. The HTTP process contains no Python.

[Read the benchmark and its limitations](bench/RESULTS.md) before sizing a deployment.

## Try it on a disposable k3s cluster

Clone [fi-core](https://github.com/jacobragsdale/fi-core),
[Trellis](https://github.com/jacobragsdale/trellis) and
[Trellis Studio](https://github.com/jacobragsdale/trellis-studio) beside this repository.
Follow [Studio's UI setup](https://github.com/jacobragsdale/trellis-studio#serve-it)
to install its dependencies, including the local Basis UI package.
The build uses Python 3.14, uv, the Linux Rust toolchain, Docker and the native
host architecture. Use a matching node architecture. The scripts below use synthetic fixtures only.

```sh
scripts/build-lab.sh
docker pull postgres:16-alpine
# On a local disposable k3s node. Pipe the same archive over SSH for a VM.
docker save postgres:16-alpine trellis-model:demo trellis-runner:demo | sudo k3s ctr images import -
export KUBECONFIG=/path/to/disposable/kubeconfig
scripts/lab.sh
kubectl -n trellis-smoke port-forward service/trellis 19821:8821
```

The installer creates a fresh namespace named `trellis-smoke` and stops if it exists.
The lab uses the default storage class, single-node storage, offline image tags and
temporary PostgreSQL. Open `http://127.0.0.1:19821` with username `demo` and the token in
`.lab/token`. The runner also accepts bearer tokens. Keep the lab on loopback.

In another terminal, run the following from the runner checkout.

```sh
../trellis-studio/.venv/bin/python tests/smoke.py http://127.0.0.1:19821 --token .lab/token --all
node tests/browser.mjs http://127.0.0.1:19821 .lab/token --all
```

For a failover test, stop the port-forward and keep the disposable kubeconfig selected.
Run `python3 tests/recovery.py`. It takes the test Deployment down while a municipal
ladder Job is active, starts two replicas, retries the request through both, removes the
completed Job and checks its logs. It restores one replica. Use only in a dedicated lab.
Discard the lab VM or delete the specific test namespace when finished.

## Request lifecycle

1. Export a versioned catalogue in model CI using
   `python -m trellis_studio.worker --export catalog.json --version RELEASE --image REPOSITORY@sha256:DIGEST`.
   The exporter packages ModelDetail, parameters, presets, ViewSpec v1 and the dated
   synthetic book. The registry validates definitions and the Job validates data bindings.
   Run the Studio model and view tests before publishing.
2. The server checks the catalogue, release identity, caller, request shape and scope.
   The same release ID must always refer to the same catalogue bytes. The server
   stores the original request as text so that numbers such as `1.0` reach the model
   intact. A durable insert returns HTTP 202. Repeat the exact bytes and
   `Idempotency-Key` for a retry. Reusing a key for a different operation or body
   returns 409. The key is scoped to one owner in one database.
3. A background Tokio loop claims rows using leases and deterministic Job names.
   A short transaction serializes capacity admission. The separate control pool
   has four connections and the HTTP pool has sixteen per replica. A Job uses a
   fixed service account, CPU and memory limits, a 15-minute deadline and zero
   Kubernetes retries. Its only input mounts are the attempt directory and,
   for a replay or sweep, the read-only base output. The Job has no API token.
4. The Python entry point validates parameters using the model's Pydantic class
   before loading the synthetic data. A bad parameter produces a failed run with
   field paths. The Job solves the whole portfolio plan or bounded sweep, computes
   the model's tables and rollups, writes structured log events, and atomically
   publishes its outcome last in a Pod-specific directory.
5. Rust checks the attempt identity, manifest paths, declared sizes and datasets.
   A conditional SQL update publishes one outcome. A later cancellation or stale
   lease cannot overwrite a terminal result. Rejection, solver faults, partial
   acceptance, cancellation and infrastructure errors are distinct. A failed
   operation requires a new submission for another attempt.
6. The UI reads the run's pinned view and named datasets. If the view cannot be
   decoded, it keeps logs and file links available. A change to a formula or a
   supported panel is a model release. A new panel type still needs a renderer.

## API

All paths have the prefix `/api`. Every authenticated principal can use the configured
catalogue and see only their own run history. Keep the database and volume together.
Run IDs, owners and published files are immutable. Never recycle an ID within a
running replica's cache lifetime.

| Method and path | Contract |
| --- | --- |
| GET /health | Database counts, release and Trellis version |
| GET /models, /models/{model}, /models/{model}/portfolios | Current catalogue, form and paged book |
| POST /runs | `{"model_id":"inst_allocator","preset_id":"default","params":{}}` with Idempotency-Key |
| POST /runs | Add `replay_from_run_id` to replay a saved run of the same model and release. Leave out portfolios. |
| GET /runs, /runs/{id} | Filter and page summaries, or read status and results |
| GET /runs/{id}/model | Pinned ModelDetail from the original release |
| POST /runs/{id}/cancel | Send `X-Trellis-Request: cancel` to record cancellation intent |
| GET /runs/{id}/logs | Tail or resume with cursor and limit. Default 100 events, maximum 200. |
| GET /runs/{id}/manifest | Published filenames and lengths. Studio's ZIP endpoint remains separate. |
| GET /runs/{id}/files/{name} | A manifest-listed file, including nested snapshot paths |
| GET /runs/{id}/analysis/{dataset} | Prepared Arrow stream, including display metadata |
| POST /sweeps | `{"base_run_id":1,"mode":"presets","preset_ids":["default","pooled"]}` or grid with param_name and values. Same key rules. |
| GET /sweeps, /sweeps/{id} | Sweep history and model-computed points. A promoted point starts a replay. |

The pilot accepts at most 128 KiB per request, 64 outstanding requests per
owner and 256 overall. It dispatches two Jobs at a time by default. Configure
`RUNNER_SLOTS` from 1 through 64 consistently across replicas. A sweep has
at most 15 variants. The runner limits concurrent large downloads to 32 per
replica and streams in 128 KiB chunks after releasing the SQL connection.
Small files up to 2 MiB share a 64 MiB cache. Completed status and default
log pages have 16 and 8 MiB budgets. Keys include the authenticated principal.
A 429 response carries Retry-After. Status polling never contacts Kubernetes.

The log endpoint reads selected structured events, capped at 1 MiB per attempt.
The worker records up to 500 events and a final event. Raw container output is
available separately to cluster operators. Runs and logs survive Pod cleanup.
The pilot does not expire saved files. Set an explicit retention policy before
using it with real data.

## AKS rollout checklist

See the [porting steps](docs/porting.md) for file locations and verification.

- Use a dedicated execution namespace, workload identities, TLS, a managed PostgreSQL
  database, a shared read-write-many volume with atomic rename and compatible UID
  permissions, and immutable image digests. Test storage latency and visibility.
  This adapter uses filesystem paths. It has no native Blob Storage or SQL Server driver.
- Start from `deploy/runner.yaml` and replace the offline image tag and pull policy.
  Provide `DATABASE_URL`, `RUNNER_USERS` and the catalogue. Use separate configuration
  per environment. Keep `RUNNER_OFFLINE_LAB`, `RUNNER_DEMO` and `RUNNER_LOCAL_PYTHON`
  unset. Set the replica count, connection budget and scheduling limits for the cluster.
- The lab's static token map, dated synthetic books, shared trust in model images and
  placeholder data loader are pilot choices. Integrate the organization's identity
  provider, per-book authorization and actual data source. Limit who can publish
  model images. Enforce image, identity, mount and resource restrictions through
  cluster admission policy. A credential that can create Jobs is privileged.
- Define retention, log redaction, scheduled capacity, per-source quotas and alerting.
  Confirm resource limits for each real model. Validate failover and cancellation under
  sustained mixed traffic. AKS and the work fork require their own contract run.
- The existing FastAPI preview still provides order workflows, detailed portfolio
  inspection and cross-run differences. The Rust workspace covers runs, replays,
  sweeps, results, logs and cancellation. There is no live order routing.

## Development

Use `cargo test --release --locked` and
`cargo clippy --release --all-targets --locked -- -D warnings`. The optional local
subprocess backend is for single-replica tests only. The benchmark guide shows how
to start it. Never share a database across local and Kubernetes backends.
