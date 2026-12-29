#!/usr/bin/env bash
# Build the two images and release metadata for the synthetic lab only.
set -euo pipefail
cd "$(dirname "$0")/.."
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 RAYON_NUM_THREADS=2
mkdir -p .lab target
root=$PWD
(
    cd ../trellis-studio
    uv sync --locked
    .venv/bin/python -m trellis_studio.worker --export "$root/.lab/catalog.json"
    cd ui
    npx vp build --mode runner --outDir "$root/target/ui"
)
scripts/model-image.sh
scripts/runner-image.sh
