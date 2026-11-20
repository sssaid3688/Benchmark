#!/bin/bash
set -euo pipefail
ROOT=/bench/B300/Hadamard
TE=/bench/B300/TransformerEngine
RESULT=/bench/B300/results/hadamard_ablations
DEST=$TE/transformer_engine/common/hadamard_transform/row_cast_col_hadamard_transform_cast_fusion.cu
INST=/usr/local/lib/python3.12/dist-packages/transformer_engine/libtransformer_engine.so
mkdir -p "$RESULT"
cp "$INST" "$RESULT/baseline_original.so"
restore() { cp "$RESULT/baseline_original.so" "$INST"; cp "$ROOT/src/doublewarp_fusion.cu" "$DEST"; }
trap restore EXIT
for v in baseline no_had no_dq no_had_no_dq no_scale_chain no_fp4_convert; do
  if [ "$v" = baseline ]; then src="$ROOT/src/doublewarp_fusion_ablation.cu"; else src="$ROOT/src/generated_ablation/$v.cu"; fi
  echo "BUILD $v $(date -u)" | tee -a "$RESULT/progress.log"
  cp "$src" "$DEST"
  ninja -C "$TE/build/cmake" -j 4 transformer_engine > "$RESULT/build_${v}.log" 2>&1
  cp "$TE/build/cmake/libtransformer_engine.so" "$INST"
  sha256sum "$src" "$INST" > "$RESULT/${v}.sha256"
  echo "BENCH $v $(date -u)" | tee -a "$RESULT/progress.log"
  python -u "$ROOT/scripts/ablation_benchmark.py" --label "$v" --output "$RESULT/$v.json" --rounds 5 --iters 20 --warmup 30 > "$RESULT/run_${v}.log" 2>&1
done
echo "DONE $(date -u)" | tee -a "$RESULT/progress.log"
