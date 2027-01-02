#!/usr/bin/env bash
# Linux amd64 builder. Stage wheel contents on disk so the image needs no package credentials.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p target
stage=$(mktemp -d "$PWD/target/model.XXXXXX")
cleanup_image_context() {
  rm -r -- "${stage:?}"
}
trap cleanup_image_context EXIT
for repo in ../fi-core ../trellis worker examples; do
  uv build "$repo" --wheel --out-dir "$stage/wheels"
done
uv export --frozen --no-dev --no-emit-local --no-hashes --output-file "$stage/deps.txt" >/dev/null
uv pip install --python 3.14 --target "$stage/site" --no-deps -r "$stage/deps.txt" "$stage"/wheels/*.whl
cat > "$stage/Dockerfile" <<'DOCKER'
FROM python:3.14-slim-trixie
COPY site /opt/model
# A Job is a new process each time, and cannot keep what it compiles: without this, it compiles every library it imports.
RUN python -m compileall -q -j 0 /opt/model
ENV PYTHONPATH=/opt/model PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
USER 10001
ENTRYPOINT ["python","-m","trellis_worker"]
DOCKER
docker build -t "${1:-trellis-model:demo}" "$stage"
