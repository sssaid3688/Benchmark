#!/bin/bash
set -euo pipefail
ROOT=/bench/B300/Hadamard
TE=/bench/B300/TransformerEngine
RESULT=/bench/B300/results/hadamard_ablations
DEST=$TE/transformer_engine/common/hadamard_transform/row_cast_col_hadamard_transform_cast_fusion.cu
INST=/usr/local/lib/python3.12/dist-packages/transformer_engine/libtransformer_engine.so
restore() { cp "$RESULT/baseline_original.so" "$INST"; cp "$ROOT/src/doublewarp_fusion.cu" "$DEST"; }
trap restore EXIT
src=$ROOT/src/generated_ablation/no_had_no_dq_no_sf_store_b300.cu
cp "$src" "$DEST"
ninja -C "$TE/build/cmake" -j 4 transformer_engine > "$RESULT/build_no_sf_store.log" 2>&1
cp "$TE/build/cmake/libtransformer_engine.so" "$INST"
sha256sum "$src" "$INST" > "$RESULT/no_sf_store.sha256"
python -u "$ROOT/scripts/ablation_benchmark.py" --label no_had_no_dq_no_sf_store --output "$RESULT/no_sf_store.json" --rounds 5 --iters 20 --warmup 30 > "$RESULT/run_no_sf_store.log" 2>&1
