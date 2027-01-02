# Adapting the runner to AKS

The work fork has its own Trellis API. Trace one successful run and one invalid
request through that fork first. Match the inputs, saved outputs and failure
semantics before choosing any code to reuse.

## Future Trellis CLI

**Proposed change to Trellis.** Let the model image use the Trellis CLI as its
Job entry point. Rust still creates and monitors a Kubernetes Job per request.
The Python model and its dependencies stay isolated from HTTP traffic.

The proposed syntax below uses two new flags, `--output` and `--build-views`.
Neither is implemented here.

```text
trellis run inst_allocator --params /work/params.json --output /work/results --build-views
```

Today's [entry point](../worker/src/trellis_worker/__main__.py)
reads `$JOB_DIR/request.json` and writes into `$JOB_DIR/$POD_UID/`.

Before retiring the adapter, give Trellis a versioned way to do the following.

1. Accept the request envelope or map it to CLI inputs. Preserve the request ID,
   release, attempt, as-of date, portfolio selection and exact parameter types.
   Apply the preset and overrides, then run the model's Pydantic validation
   before fetching data. Return safe field paths for invalid input.
2. Run the model, save the native snapshot and invoke its declared analysis hooks.
   Validate the tables against the pinned fi-core view. Write Arrow streams, the
   summary and any JSON projections the UI needs. Keep formulas in model code.
3. Emit bounded structured events. Publish the manifest and terminal outcome
   atomically **after** closing all outputs. Preserve identity, relative paths,
   byte lengths and the distinction between rejection, partial success and failure.
   Define how exit codes map to these outcomes. The [controller](../src/controller.rs)
   rejects stale or incomplete results.
4. Compare both entry points on the same fixtures, including an invalid parameter,
   partial run, interrupted write and replay. Test reading older releases.
   Define separate paths for catalogue export, sweeps, comparisons and paper
   orders before removing the worker. A direct solve alone covers none of those.

## Where to adapt this example

Find integration points with `git grep -n 'PORT:' -- src deploy worker examples ui '*.toml'`.

| Concern | Files to inspect | Work to verify |
| --- | --- | --- |
| Packages | `pyproject.toml`, `ui/pnpm-workspace.yaml`, `examples/tests/test_parallax_layouts.py` | Pin the fork, fi-core and Basis UI. Check view layouts against the installed UI. |
| Identity | `src/main.rs`, `ui/src/sign-in.ts`, `ui/src/shell/shell.tsx`, `ui/playwright.config.ts` | Replace demo tokens, check book access and recheck mutable entitlements on cache hits. Test the deployed browser. |
| Model release | `examples/src/trellis_examples/meta.py`, `worker/src/trellis_worker/__main__.py`, `worker/src/trellis_worker/results/catalog.py`, `src/api.rs` | Replace the fixed book and date. Export the catalogue with a unique version and pinned model image digest. |
| Release checks | `src/main.rs`, [release-check.md](release-check.md) | Register candidates by digest, name reviewers from the identity provider and agree each model's checks with whoever tests it. |
| Data | `environments.toml`, `examples/src/trellis_examples/datasets/source.py` | Map dated warehouse queries, keys and snapshot storage. Inject credentials outside Git. |
| Fixtures | `examples/src/trellis_examples/market/curves.py`, `examples/src/trellis_examples/market/institutional.py`, `examples/src/trellis_examples/market/muni_accounts.py` | Replace synthetic curves, tax lots and trade history. Review reserve, capital, tax and ticket policies with their owners. |
| Kubernetes | `src/jobs.rs`, `deploy/runner.yaml` | Pin images by digest, restrict Job identity and mounts, enforce resource limits and test admission policy. Leave offline, demo and local Python options unset. |

## Faster Jobs

On 2 January 2027 a Job for 1,000 portfolios went from 8.3 s to 0.85 s, most of it in Trellis 0.9.0 and
fi-core 0.6.0. Read the [porting guide](https://github.com/jacobragsdale/trellis/blob/main/docs/porting-faster-runs.md)
before porting any of it. Its part 5 covers this repo. The example models now return tables by column, which
needs Trellis 0.9.0. The image build now compiles bytecode, and has yet to be tried with a real build.

## Capacity and recovery

The lab defaults to two concurrent Jobs. Set `RUNNER_SLOTS` consistently across
replicas. Admission caps outstanding requests at 64 per owner and 256 overall.
Measure queue delay, model runtime, log polling and artifact reads separately.
Test using the work data sizes and burst pattern before choosing limits.

Keep PostgreSQL and the shared volume in sync through backup, restore and rollback.
Test atomic rename and cross-node visibility. Keep release catalogues and images
for accepted work. Configure retention and operator logging. The lab keeps files
indefinitely and only exposes selected structured events through the API.

## Not verified from here

- SQL Server and Oracle access, warehouse performance and production data quality.
- Windows sign-in, Citrix and Azure DevOps package feeds.
- AKS identity, private registry, shared storage, failover and live workload limits.
- Order routing. The example validates a paper ledger against saved proposals.
