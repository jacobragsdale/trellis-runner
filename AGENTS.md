# Trellis Runner

One Rust binary owns HTTP, PostgreSQL state transitions and Kubernetes Job dispatch.
Keep model-specific names, parameter validation, KPI calculations and chart layout
out of the server. Model examples belong in tests and sample requests. Do not
re-encode parameter JSON before writing the Job request.

- See README.md for the lab and API. Tests use synthetic data in disposable storage.
- Use `cargo fmt --check`, `cargo test --release --locked`, and
  `cargo clippy --release --all-targets --locked -- -D warnings`.
- Preserve owner scoping at every read, including cache hits. Keep SQL transactions
  short. Never hold a connection while serving file bytes or calling Kubernetes.
- Check the caller's kubeconfig and use a dedicated test cluster for live tests.
  The recovery test scales down the lab runner. The lab manifest and image tags
  are unsuitable for production.
- Keep credentials, catalogues, datasets and local result files out of Git. Use
  `.lab/` for private configuration and `target/` for build and test output.
- The UI, worker and synthetic models live in `ui/`, `worker/` and `examples/`.
  Run the Python checks and UI tests in the README. Regenerate the client
  from `ui/openapi.json` after contract changes. Never edit generated files by hand.
- The sibling fi-core package owns the view specification. Trellis owns model execution.
  Read each checkout's instructions before editing it.

For model and UI changes, consult `docs/models-and-views.md` and `docs/ui-design.md`.
Keep model names out of `ui/src`. Use the release-specific view on run pages and
read ticket prices from the JSON projections. Keep mutation keys stable for retries.
Run browser tests with a single worker. The test launcher starts its own database.
