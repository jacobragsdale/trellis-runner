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
- The sibling Studio checkout contains the model worker, OpenAPI and UI. The
  sibling fi-core package owns the view specification. Read each checkout's
  instructions before editing it.
