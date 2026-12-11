# LP-FA4 普通计数器入口

CPU 准备与本地/远端合成检查完成；此准备过程没有运行 GPU。实际 runtime 结果以每次输出目录为准。

`run_lp_ncu_single.py` 默认只打印计划。运行时固定 B1/H40/D128、非因果、预热10次、正式主核1次，S只能170100或510300。默认选择 `mxfp8_broadcast_b1`，也可显式default。沿用原 `bench_lpfa4.py`、原8case accuracy gate和source/package/input检查；没有改upstream或设置额外CuTe导出环境变量。

NCU使用 `--profile-from-start off`，由driver的cudaProfilerStart/Stop限定主核；quantization/JIT/warmup在捕获外。固定原10项普通硬件指标，clock-control=none，完全省略pipeline-boost-state，不增加SourceCounters或软件SASS指标。接受不超过5passes；日志一旦宣布超限就终止自己的进程，CSV再次检查。若NCU只在结束时报告pass数，属于事后拒收，不能声称预先硬性阻止了第6pass。

```bash
cd /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201
python3 -u run_lp_ncu_single.py --run --arm mxfp8_broadcast_b1 --sequence 170100 --out-dir /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_ncu_broadcast_170100_v2
python3 -u run_lp_ncu_single.py --run --arm mxfp8_broadcast_b1 --sequence 510300 --out-dir /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_ncu_broadcast_510300_v1
```

只由root顺序调度，输出目录必须新建。170100_v1因为最初monitor间隔不足而未启动GPU；保留失败证据。已修正为每次查询后至少等0.5秒，两次全GPU利用率0观察可满足启动门槛。不能假定 `pmon -c1` 会阻塞1秒。

每批保留原始NCU report/CSV、日志、capture事件、pmon原文与进程/配置查询。result分别列有效FLOPs、真实FP8 ops/Tensor inst、TC/TMEM/issue原指标、TMEM原单位；不套用C++ CTA模型，也不把TC active当作有效算力利用率。NCU时延仅供诊断，不替代NSYS性能。

真实报告导出的kernel名与report SHA直接记录。offline source/SASS导出不新增GPU指标，单独记成功状态；`exact_cubin_identity_verified=False` 明确表示没有证明与另一个cubin逐字节相同。未设置KEEP_PTX/KEEP等环境，避免无说明改变accuracy metadata。后续需要PTX/cubin时另记导出环境及来源。

## 空闲驻留进程的观察

`idle_resident_monitor.py` 在线程中运行只读pmon和已有进程/时钟查询。允许只保留上下文、SM/MEM为0的foreign进程；不再仅凭其占用显存拒绝启动。全GPU利用率连续两次为0、跨度至少0.5秒且未观察foreign活动才开始。若foreign进程出现SM/MEM>0，对应采样窗口标 `FOREIGN_GPU_ACTIVITY_OBSERVED_EXCLUDE_PERFORMANCE`；配置变化同样标排除。

`-`、缺失PID、不支持pmon、采样不足或短于2秒的capture标 `PROCESS_ACTIVITY_OBSERVATION_UNKNOWN`。启动全局空闲但逐PID状态未知时允许采集，最终仍保留UNKNOWN。pmon中出现而compute-apps查询时已退出的PID也保留；不会把它当成从未活动。两次采样之间的短任务仍可能漏检，不宣称独占。LP有host capture边界；自有C++只有全进程观察边界，初始化/warmup/reporting期间的活动可能导致保守排除。

`lp_capture_hook_resident.py` 是LP的host事件/空档适配，原driver不变。自有H40短批可把入口换为 `run_own_h40_resident.py`，其余 `--phase/--arm/--sequence/--accuracy-gate/--samples/--out-dir/--run` 参数与原 `run_own_h40_opportunistic.py` 完全相同；仅替换host监控，继承原精度、二进制身份和NSYS主核计时检查。此新入口尚未GPU实跑，不能用CPU检查代替运行证据。

CPU检查：`python3 check_lp_ncu_cpu.py`。覆盖idle/active/unknown、已退出PID、样本过期、短窗口unknown、固定10metrics、samples1/warm10、API capture和none/omit。
