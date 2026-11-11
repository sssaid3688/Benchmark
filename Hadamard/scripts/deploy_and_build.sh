#!/usr/bin/env bash
# Build a private library inside the existing TE container.
set -euo pipefail
CONTAINER="${CONTAINER:-te-base}"
TE_ROOT="${TE_ROOT:-/workspace/hadamard_opti/TransformerEngine}"
VARIANT="${HADAMARD_VARIANT:-optimized}"
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="${HADAMARD_BUILD_DIR:-/tmp/benchmark_hadamard_small_opti/$VARIANT}"
case "$VARIANT" in
    optimized) SOURCE="$ROOT/src/doublewarp_fusion.cu" ;;
    baseline) SOURCE="$ROOT/src/baseline_doublewarp_fusion.cu" ;;
    *) echo "HADAMARD_VARIANT must be optimized or baseline" >&2; exit 2 ;;
esac
docker exec "$CONTAINER" mkdir -p "$BUILD_DIR/src"
docker cp "$SOURCE" "$CONTAINER:$BUILD_DIR/src/$(basename "$SOURCE")"
docker cp "$ROOT/scripts/build_private.py" "$CONTAINER:$BUILD_DIR/build_private.py"
docker exec "$CONTAINER" python3 "$BUILD_DIR/build_private.py" \
    --te-root "$TE_ROOT" --source "$BUILD_DIR/src/$(basename "$SOURCE")" \
    --out-dir "$BUILD_DIR"
echo "Run: HADAMARD_VARIANT=$VARIANT bash \"$ROOT/run.sh\" --nsys --shape-idx 0"
