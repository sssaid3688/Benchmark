#!/bin/bash
set -euo pipefail
ROOT=/bench/B300/Hadamard
TE=/bench/B300/TransformerEngine
RESULT=/bench/B300/results/hadamard_ablations
DEST=$TE/transformer_engine/common/hadamard_transform/row_cast_col_hadamard_transform_cast_fusion.cu
INST=/usr/local/lib/python3.12/dist-packages/transformer_engine/libtransformer_engine.so
restore() { cp "$RESULT/baseline_original.so" "$INST"; cp "$ROOT/src/doublewarp_fusion.cu" "$DEST"; }
trap restore EXIT
for v in no_had_no_dq no_had_no_dq_no_sf_store_b300; do
 cp "$ROOT/src/generated_ablation/$v.cu" "$DEST"
 ninja -C "$TE/build/cmake" -j 4 transformer_engine > "$RESULT/build_ncu_$v.log" 2>&1
 cp "$TE/build/cmake/libtransformer_engine.so" "$INST"
 ncu --kernel-name-base demangled --kernel-name regex:row_col_rht_gemm_device --launch-count 1 --metrics gpu__time_duration.sum,dram__bytes_read.sum,dram__bytes_write.sum,lts__t_bytes.sum,l1tex__data_pipe_lsu_wavefronts.sum --export "$RESULT/${v}_ncu" --force-overwrite python "$ROOT/scripts/benchmark.py" --nsys --shape-idx 5 --fm 1 --warmup 0 --iters 1 > "$RESULT/${v}_ncu.log" 2>&1
 ncu -i "$RESULT/${v}_ncu.ncu-rep" --page raw --csv > "$RESULT/${v}_ncu.csv"
done
