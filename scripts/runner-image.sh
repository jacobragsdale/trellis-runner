#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
CARGO_BUILD_JOBS=3 cargo build --release --locked
mkdir -p target/ui
stage=$(mktemp -d "$PWD/target/runner.XXXXXX")
cleanup_image_context() {
  rm -rf -- "${stage:?}"
}
trap cleanup_image_context EXIT
cp target/release/trellis-runner "$stage/"
cp -r target/ui "$stage/"
chmod 755 "$stage/trellis-runner"
chmod -R a+rX "$stage/ui"
cat > "$stage/Dockerfile" <<'DOCKER'
FROM debian:trixie-slim
COPY trellis-runner /bin/trellis-runner
COPY ui /ui
USER 10001
ENTRYPOINT ["/bin/trellis-runner"]
DOCKER
docker build -t "${1:-trellis-runner:demo}" "$stage"
