# H40 native/allhw 空档短批

`run_own_h40_opportunistic.py` 是新建独立 wrapper，不改原 native/allhw 二进制或 LP 驱动。默认只输出计划；没有 `--run` 不启动 GPU。2026-12-01 已完成本地 CPU fixture 和远端两臂实际 artifact audit，本次准备阶段没有运行 GPU。

输入范围固定 B1/H40/D128；性能只允许 q170100、q510300。每次仅一个 arm、一个 shape，预热10次，正式2或3次。复用 `run_ablation.kernel_times`，要求 NSYS 中恰有 `10+samples` 次 FA 主核，丢弃前10次，仅计算其余主核 GPU duration；不混入初始化、预处理、等待、启动或同步的主机耗时。

两臂二进制 SHA 和既有 exact-module 记录、H16 q129/q8193 golden 已核对。现有记录没有 H40 正确性门，因此先按每臂运行 q129、q8193 的 H40 golden，各 warm0/iter1。门保存二进制/manifest provenance、原日志 SHA、O/LSE 误差和非有限计数，性能入口重新核验。

从远端实验目录运行，以下命令是交给 root 调度的接口，本次未执行：

```bash
python3 run_own_h40_opportunistic.py --phase accuracy --arm native_rebuild --out-dir own_h40_accuracy_native_rebuild_v1 --run
python3 run_own_h40_opportunistic.py --phase accuracy --arm allhw_exp --out-dir own_h40_accuracy_allhw_exp_v1 --run

python3 run_own_h40_opportunistic.py --phase perf --arm native_rebuild --sequence 170100 --samples 2 --out-dir own_h40_perf_native_q170100_v1 --run
python3 run_own_h40_opportunistic.py --phase perf --arm allhw_exp --sequence 170100 --samples 2 --out-dir own_h40_perf_allhw_q170100_v1 --run
python3 run_own_h40_opportunistic.py --phase perf --arm native_rebuild --sequence 510300 --samples 2 --out-dir own_h40_perf_native_q510300_v1 --run
python3 run_own_h40_opportunistic.py --phase perf --arm allhw_exp --sequence 510300 --samples 2 --out-dir own_h40_perf_allhw_q510300_v1 --run
```

这些命令应按空档分别调度，不需要一次性占用整个时段。默认每次只等待60秒；`--gap-timeout` 上限120秒。没有空档就保留 STOPPED 记录且不启动该批。新批禁止覆盖旧目录，失败后不能盲目重用原目录。不会改时钟，也没有虚构的独占确认参数；外部任务后来出现会保留监控并标记干扰，超时只终止本批自己的进程组。

性能 `result.json` 与 LP 短批提供相同核心列：sequence、samples_ms、best_ms、median_ms、best_tflops 和 assessment。FLOP 口径为 `4*40*q*q*128`。LP 与我们的输入生成、布局和输出 dtype 不同，这个对照是同 shape 的算子主核吞吐比较。

监控复用 LP 的采样覆盖与时钟分类。native/allhw 二进制没有 cudaProfiler API 边界，因而这里明确标为**整个被 profile 进程的监控窗口**，包括初始化和预热；不能把这个窗口说成精确的正式 kernel 窗口，也不声称 clean/uncontended。硬件主核时延仍来自独立 NSYS GPU 区间。

仅 CPU 检查：

```bash
python3 check_own_h40_cpu.py
python3 run_own_h40_opportunistic.py --phase perf --arm native_rebuild --out-dir unused_plan_only --cpu-audit
python3 run_own_h40_opportunistic.py --phase perf --arm allhw_exp --out-dir unused_plan_only --cpu-audit
```

fixture 验证了 H40 字节数、golden/有限值拒绝、整个进程监控标签、并发标记，以及 NSYS 恰好丢弃10次预热并拒绝错误 launch 数。fixture 没有作为新 GPU 数据保存。
