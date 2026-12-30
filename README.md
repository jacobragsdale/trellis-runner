# Trellis Runner

A reference implementation for running [Trellis](https://github.com/jacobragsdale/trellis)
models in Kubernetes Jobs. One Rust service serves the React UI, accepts work and
creates Jobs. Python runs inside the model image. The ten example models use
synthetic data and paper orders.

The work fork of Trellis has diverged. Start with the [Job contract and AKS notes](docs/porting.md)
and check each interface against that fork. The [benchmark](bench/RESULTS.md)
compares HTTP workloads on this lab setup.

## Follow a run

1. The [API](src/api.rs) accepts `POST /api/runs` with an `Idempotency-Key` and
   a body like `{"model_id":"inst_allocator","preset_id":"default","params":{}}`.
   HTTP 202 means PostgreSQL recorded the request. Retry with the same key and
   original bytes. The API preserves the parameter JSON for the model.
2. The [controller](src/controller.rs) leases the request and [creates a Job](src/jobs.rs)
   for the pinned model image. The [worker](worker/src/trellis_worker/__main__.py)
   validates parameters with the model's Pydantic class before loading data.
   Validation errors appear on the run with field paths.
3. The model solves, writes a native snapshot and builds its [views and Arrow tables](docs/models-and-views.md).
   The worker publishes `outcome.json` last. Rust checks the attempt and file manifest
   before making the result visible to its owner.
4. Under `/api/runs/{id}/`, the UI reads `model` for the original view, `logs` for
   structured events and `analysis/{dataset}` for Arrow. [Saved reads](src/artifacts.rs)
   need no Python or Kubernetes calls. See the [UI API contract](ui/openapi.json).

Replays and sweeps reuse saved inputs. Comparisons and paper orders run as Jobs
with read-only access to prior results. A paper batch commits only if the order
book revision still matches. Nothing routes orders to a venue.

A [release check](docs/release-check.md) holds a candidate version of a model against
the live one. A reviewer sees what changed, tries it and signs it off.

## Future Trellis support

We want the Job to invoke `trellis run` directly. Today `python -m trellis_worker`
adapts the request, calls Trellis and publishes UI-ready results. The
[proposed CLI contract](docs/porting.md#future-trellis-cli) describes what Trellis
would need to take over. Keep validation and analytics in the model container.

## Setup

Use Linux, Python 3.14, uv, Rust, Docker and Node with Vite+. Clone Trellis and
[fi-core](https://github.com/jacobragsdale/fi-core) beside this checkout. Build the
[Basis UI package](https://github.com/jacobragsdale/basis-ui/tree/main/packages/ui)
and place its tarball at `../basis-ui-dist/basis-ui.tgz`. Its checksum must match
the UI lockfile.

```sh
uv sync --locked
(cd ui && npx vp install --frozen-lockfile && npx playwright install chromium)
python3 ui/e2e/serve.py 8821
```

Open <http://127.0.0.1:8821>. This builds the UI and binary, starts a disposable
PostgreSQL container and seeds examples using local Python subprocesses. Ctrl-C
cleans up the test data. Use separate databases for local and Kubernetes runs.

## Disposable k3s lab

Use a dedicated single-node cluster with a default storage class and matching CPU
architecture. The image import below runs on the node. For a VM, pipe the archive
over SSH. Check the kubeconfig before running the installer.

```sh
scripts/build-lab.sh
docker pull postgres:16-alpine
docker save postgres:16-alpine trellis-model:demo trellis-runner:demo | sudo k3s ctr images import -
export KUBECONFIG=/path/to/disposable/kubeconfig
scripts/lab.sh
kubectl -n trellis-smoke port-forward service/trellis 19821:8821
```

Sign in at <http://127.0.0.1:19821> with `demo` and the token in `.lab/token`.
Keep the port on loopback. In a second terminal run

```sh
.venv/bin/python tests/smoke.py http://127.0.0.1:19821 --token .lab/token --all
node tests/browser.mjs http://127.0.0.1:19821 .lab/token --all
```

For failover testing, stop the port-forward and run `python3 tests/recovery.py`
with the same disposable kubeconfig. **This takes down the lab Deployment** during
a solve, tests recovery with two replicas and restores one. Discard the VM or
delete the lab's `trellis-smoke` namespace when done.

## Checks

```sh
cargo fmt --check
cargo test --release --locked
cargo clippy --release --all-targets --locked -- -D warnings
uv run ruff check worker examples
uv run ty check
uv run pytest
python3 tests/release_checks.py
(cd ui && npx vp check && npx vp test run --maxWorkers=2)
(cd ui && npx playwright test --workers=1)
```

After editing `ui/openapi.json`, run `(cd ui && npx vp run client-pull)` and
commit the generated client.
