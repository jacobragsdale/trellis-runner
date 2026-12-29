#!/usr/bin/env bash
# The comparison server belongs to the pre-migration revision, never the worker image.
set -euo pipefail
cd "$(dirname "$0")/.."
parent=47ebb564ff8350df2dacde54a9c02dcd9ec78792
mkdir -p target
stage=$(mktemp -d "$PWD/target/reference.XXXXXX")
cleanup_reference() {
  rm -r -- "${stage:?}"
}
trap cleanup_reference EXIT
git archive "$parent" pyproject.toml uv.lock README.md src | tar -xf - -C "$stage"
uv venv --allow-existing --python 3.14 target/bench-env
uv export --project "$stage" --frozen --no-dev --no-emit-local --no-hashes --output-file "$stage/deps.txt" >/dev/null
uv pip install --python target/bench-env/bin/python --no-deps -r "$stage/deps.txt" \
  ../fi-core ../trellis "$stage" uvloop==0.24.0 httptools==0.9.0
