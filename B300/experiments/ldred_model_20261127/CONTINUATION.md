# Active goal checkpoint

The full goal remains unfinished: prioritize valid LD.RED FA ablation, then derive theoretical resource/dependency cycles and a justified performance ceiling, compare against measured FA. Do not infer theoretical cycles by inverting measured FA TFLOPS, and do not tune a model to make it look close.

Remote: ubuntu@89.124.39.154. Worktree `/workspace/oyhj/Bench/Benchmark_b300_ldred_model`, branch `b300-fa-ldred-model-20261127`, based on fixed revision `dd578affc`. CUTLASS is a read-only symlink to the accuracy worktree's submodule at `2e602843e75100d0e03934efb386b3e1e35d7907`; do not stage this gitlink-to-symlink change.

Running job (revalidate with ps before relying on this): remote Python PID **3990520**, local exec session **77058**, script `B300/experiments/ldred_model_20261127/run_ablation.py`. It is waiting for an exclusive GPU window, with 10-second idle guard. Its parent SSH process keeps it alive. The user explicitly agreed to run when GPU is free. Do not stop foreign processes. Last foreign work was a Python 70B equivalence sweep in `/workspace/cy/...` and NVFP4 FA benchmarks in `/workspace/wzg/...`, both unrelated to this task; PIDs change.

The job log is `B300/experiments/ldred_model_20261127/runner.log`. No new correctness/performance results yet at the time of this checkpoint. Check it and current GPU process state, rather than assuming it is still waiting. If a process disappears, inspect final logs before restarting.

## Finished evidence

- Three binaries built in `/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8/`: `b300_fa_ldred32`, `b300_fa_load32_max`, `b300_fa_load64_max`.
- LD.RED32 vs plain32+max changes only two x32 score load instructions per thread per tile and the reduction; it avoids confounding granularity. Plain64 is an additional control.
- `binary_audit.json` shows exact opcode-count differences for the real fixed-shape ResidualMask kernel: main A/B has -4 LDTM.STAT.x32, +4 LDTM.x32, +32 FMNMX3.FTZ, all other opcode counts identical. 4936 vs 4968 SASS instructions total. Static global counts include both masked and unmasked paths; not dynamic cycles!
- All three use REG=128 STACK=88 SHARED=1024 LOCAL=0 in cuobjdump; dynamic shared occupancy still needs runtime confirmation.
- Full kernel SASS saved locally and remotely. Source snapshots locally in `source/` are the original fixed baseline, not modified controls.
- Independently compiled `primitive_microbench` and `tmem_microbench` in experiment directory. They have not run. Arithmetic audit verifies 64*ILP intended operations and neg-folded EX2; updated audit also verifies operation placement between clock reads.
- TMEM microbench host output validation was added and rebuilt; confirm latest build status/log and regenerate its SASS before using it.
- `MODEL_NOTES.md` explains experimental protocol, proven initial resource math, and unresolved modeling questions.

## Next work

1. Follow live ablation job. It should run 21 golden checks, compare O/LSE output hashes for A/B/C, then 36 NSYS runs (six shapes × three arms × two orders). Warmup=10, samples=10 per run, best of 20 per arm per shape. Shapes: H16 S8192/16384/170100/510300; H40 S170100/510300. If it fails, fix actual error and resume without overwriting evidence unnecessarily.
2. NSYS schema has been checked against an existing SQLite export and matches `kernel_times` fields. Exact kernel durations come from CUPTI GPU start/end, discarding ten warmup main kernels, not driver event averages.
3. Run `summarize_ablation.py` when data exists. It emits completed shape comparisons only and marks full completion separately.
4. After priority ablation, run independent primitive calibrations on idle GPU with telemetry. The `monitored_run` helper only allows binaries under the FA build prefix `b300_fa_`; copy microbench executables into that directory under distinct such names or explicitly extend the helper's allowlist. Do not launch them concurrently with the FA job. Raw output fits use `analyze_primitives.py`; distinguish ILP throughput, ILP=1 latency, and CVT2's combined feedback chain.
5. NCU metric catalog saved remotely. The correct FP8 metric base is `sm__ops_path_tensor_op_utcqmma_src_fp8_dst_fp32_sparsity_off`; `sm__inst_executed_pipe_fmaheavy`, `fmalite`, `xu`, `tmem`, `tc` exist. Collect peak_sustained values plus counters/occupancy on current corrected binaries, not old pre-fix NCU logs. NCU replay time must not become performance results.
6. Complete resource and recurrence theory. Source has double S/P buffer, single O accumulator, and MMA order QK(k+1) then PV(k). Correction skips O TMEM traffic when max does not change. FMA emulation is 6/32 pairs (18.75%). Current unmasked softmax static body contains 32 FFMA2, 18 polynomial FFMA2, 18 polynomial FADD2, 12 polynomial max, 52 score EX2, 32 FP8 F2FP, 35 FADD2 row-sum per warp, plus overhead/conditional rescale. Compiler interleaves these; avoid summing throughput costs as a serial chain.
7. `sass_schedule.py` decodes static control bits for inspection. For ldred32, manually selected steady g0 path has 284 instructions / 457 encoded stall cycles, g1 273 / 431. Paths listed in prior tool call if needed; these omit dynamic scoreboard/barrier waits and shared-resource competition and are **not** the final theoretical cycles. Need justified hardware latencies + recurrence model, and transparent uncertainty if it does not prove closeness.
8. Write final Chinese report with numerical ablation, theoretical derivation, resources vs critical recurrence, finite waves/padding, peak normalization, sources, caveats; save all useful local artifacts in this directory. Only mark goal complete when ablation and model requirements are verified.

## Primary facts / pitfalls

- B300 FP32 EX2 is 32 results/SM/cycle, twice B200. NVIDIA primary blog confirms doubling.
- HGX B300 FP8 spec 9 PFLOPS is sparse, dense 4.5 PFLOPS (datasheet footnote). At observed 148 SM × 2032 MHz × assumed 16384 FLOP/SM-cycle the same-clock peak is 4.927 PFLOPS; label normalization clearly.
- Per SM tile work = 4*128^3=8,388,608 FLOP. Ideal TC resource cycles=512; native score EX2 work=13312 results /32=416 cycles. Neither is the full pipeline period.
- Q is padded to cooperative M=256, K to N=128. S170100 covers M170240/K170112; S510300 covers M510464/K510336. Global useful FLOPs use actual S.
- Local Windows `python.exe` is a nonfunctional WindowsApps alias. Use **py -3** (Python 3.14.5), or remote python3. Simple PowerShell here-string piped to `ssh ... python3 -` is safe for ad hoc remote Python.
- No subagents authorized; do not spawn them.
