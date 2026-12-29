# Pilot to AKS

The local tests cover the synthetic example book on a disposable k3s VM. The following
steps require work-side configuration and verification. See the [model and UI porting guide](model-porting.md) for the remaining `PORT:` markers. Keep real identity settings,
connection strings and storage locations in the work deployment configuration.

1. In `worker/src/trellis_worker/__main__.py` replace the synthetic fixture and catalogue export with
   authorized dated datasets. Run the parameter and view checks in the work model
   image. Confirm Pydantic error paths are safe to disclose. Publish the model by
   digest and export a unique release. Move a large or sensitive catalogue out of
   the example ConfigMap.
2. In `src/main.rs` replace the lab token map with the approved identity integration.
   Supply a stable owner ID, enforce model and portfolio scope, and decide whether
   shared results need per-read authorization. A mutable ACL needs invalidation or
   a fresh permission check on cache hits. The current cache assumes immutable ownership.
3. In `src/jobs.rs` configure the execution identity, resource profiles and permitted
   volume mounts. Enforce the resulting template with admission policy. Check that
   the service account cannot mount unrelated secrets or impersonate other identities.
   Test image pulls, non-root permissions, timeouts and resource exhaustion.
4. In `deploy/runner.yaml` supply the pinned runner image and pull policy. Use a
   dedicated execution namespace, managed PostgreSQL, verified TLS and a shared
   filesystem. Replace the lab ConfigMap and Secrets with release-specific configuration
   and secret injection. Omit the offline and demo flags. Run schema changes with
   approved migration privileges. Do not run the lab installer in AKS.
5. Test the work fork against the actual storage provider. Confirm atomic publication,
   old release reads, quota behavior, node loss, backup, restore and retention.
   Configure a log backend for raw operator logs and an alert for stalled leases.
   Check scheduled work isolation and size the queue using observed solve times.
6. Shadow reads first. Test launches only on approved dry-run inputs. Keep previously
   accepted work draining during a rollback. Retain compatible model images, catalogues,
   SQL state and corresponding artifact directories.

The lab exercises no Azure identity, private registry, real financial data, order
system, scheduler, enterprise proxy or monitoring backend. Changing databases or using
native object storage requires an adapter and new concurrency and recovery tests.
