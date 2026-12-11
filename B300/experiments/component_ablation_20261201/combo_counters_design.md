# 原 softmax / oneadd × O 策略的普通硬件计数

状态：CPU 准备完成，runtime pending。工具为 `run_combo_counters.py`，没有运行 GPU、NCU 查询或重新编译。本轮只有 B1/H16/S170100/D128 的五臂：

- `native_publication_control_corr_native`
- `native_publication_control_corr_skip`
- `native_publication_control_corr_execute`
- `softmax_oneadd_corr_skip`
- `softmax_oneadd_corr_execute`

输入来自 `recompiled_corr_policy_v1/recompiled_corr_policy_static_audit.json`。运行前核验全部九臂 binary SHA 与 regular ResidualMask 完整函数 text，并要求对应 `recompiled_corr_policy_runs` 的九臂 smoke、identity 全部 PASS，manifest SHA、九臂 SHA 映射、base-gate SHA 链相同。逐臂核验 q129/8193 的有限性记录与 q8193 exact-module 记录。这些是该矩阵自身的门槛，不借用 native 旧实验替代新补丁验证。

## 采集与边界

每臂只采一个 NCU 主核 launch，之前预热 10 次；使用 `--launch-skip 10 --launch-count 1`。五个进程，不增加 shape、重复或 memory pack。NCU duration 只用于同条计数的诊断，**不能替换独立 NSYS 的干净主核时延**。

请求以下 10 个普通硬件指标：

| 指标 | 用途 |
|---|---|
| `gpu__time_duration.sum` | 计数采集对应 launch 的诊断时间 |
| `sm__cycles_elapsed.avg` | SM elapsed cycles |
| `sm__ops_path_tensor_op_utcqmma_src_fp8_dst_fp32_sparsity_off.sum` | 实际 FP8→FP32 dense math ops |
| `sm__inst_executed_pipe_tensor.sum` | Tensor pipe 指令工作量 |
| `sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed` | TC 硬件活跃周期比例 |
| `sm__mem_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed` | TMEM 硬件活跃比例 |
| `sm__mem_tensor_reads_op_ldt.sum` | 原始 LDT/LDTM 计数与原单位 |
| `sm__mem_tensor_writes_op_stt.sum` | 原始 STT/STTM 计数与原单位 |
| `smsp__issue_active.avg.per_cycle_active` | 发射活跃程度 |
| `smsp__warps_eligible.avg.per_cycle_active` | 平均 eligible warp |

这些完整名称全部实际出现在本地 `ordinary_compute_h16_q170100_native.csv`，SHA256 为 `b572a7d445a1c6bd8b447318c43e19671b5cd073ac439748a1a7c09ccd97a060`。该较大的 15 指标包记录为 5 passes；本轮 10 项是其子集。**不能仅凭子集假定精确 replay 数。** 每次检查 Profiling 日志与 `profiler__replayer_passes`，最大接受 5 passes；监控一旦看到 >5 即停止自己的采集并隔离记录，不继续其他臂、不自动扩大预算或重试。NCU 没有在本脚本中可预先证明 pass 数的接口；若宣布超限较晚，该次已经发生的工作仍保留为超限证据，不当成通过结果。

只传明确 metrics，不用 section、SourceCounters、source page、SASS 软件计数、globaltimer、PM/warp sampling。`--config-file off`；支持时加 `--disable-extra-suffixes`。每个 `.ncu-rep` 必须恰好包含一次当前臂的完整 regular ResidualMask 机器码，其他八臂中不同的机器码不得出现。保留原始 report、CSV、原单位、日志、时钟/功率和进程遥测。

## MMA 工作量必须相同

实际 grid 的 CTA 数 `C=1330×16=21280`，每条 Q 行处理 `N=ceil(170100/128)=1329` 个 KV step。合作 cluster 导致 Q 侧补齐为 1330 个 128-row CTA，不应减成 1329。

```text
FP8 ops       = 4 × C × N × 128³ = 237239229480960
Tensor inst   = 4 × C × N        = 113124480
```

每臂都必须精确匹配两项；任一不匹配即记录并停止。不能把工作量少做造成的活跃率或时延差解释为流水效率提高。

TC active 是聚合硬件周期占比；它可以补充图中仅有的提交侧观察，但不等于 FLOPs/理论峰值，也不提供某一 CTA 每条异步 MMA 的执行起止。图中的 QK/PV submit span 仍然只是程序提交区间；不能把这些条的宽度相加称作 MMA 实际占比。

## TMEM 模型保持独立于原始单位

下表是 LDT/STT 的逻辑 payload；不包含 MMA、UTCCP 的其他 TMEM 访问。

| 项目 | 逻辑字节 |
|---|---:|
| native score 读 `C×N×65536` | 1,853,431,480,320 |
| packed P 写 `C×N×16384` | 463,357,870,080 |
| stats 读 `C×N×1024` | 28,959,866,880 |
| stats 写 `C×(N+1)×1024` | 28,981,657,600 |
| final O 读 `C×65536` | 1,394,606,080 |
| O full-execute 每侧额外 `U=C×(N−1)×65536` | 1,852,036,874,240 |

full-skip 的 `U=0`，full-execute 使用上表 U；native 自然策略的 U 未知。oneadd 没有 score load，**P store、stats 和 final O 读仍保留**。因此每臂逻辑读为 `score + stats_read + final_O + U`，逻辑写为 `P + stats_write + U`。

程序保留硬件 raw read/write 与原单位，并分别记录强制策略的 `logical_read/raw_read`、`logical_write/raw_write`，以及 execute−skip 的 raw 读写差。比例是否相同是待观测结果；不预设因子 256，不把 catalog 的 byte 标签擅自重新定义为 transaction/sector，不用模型换算直接宣称真实 TMEM 带宽。自然策略只记录消去未知 U 后的模型比值假设。原 softmax/oneadd 同一强制策略的 score 差也只在原值与模型之间核对，不掺入自然 O 跳过率变化。

## 调度命令

默认只是 CPU 计划：

```bash
python3 run_combo_counters.py
```

外部调频任务整组结束或用户暂停后，root 确认五臂共用独占时钟窗口，再执行：

```bash
python3 run_combo_counters.py --run --exclusive-clock-window-confirmed \
  --clock-window-note '填写实际已确认的独占时钟条件' \
  --manifest recompiled_corr_policy_v1/recompiled_corr_policy_static_audit.json \
  --gates-dir recompiled_corr_policy_runs \
  --out-dir combo_counter_runs
```

脚本与依赖放在实验目录，使用最新 `run_p32_full.py` 的无排队监控、`run_keep_score_load_nop.py` 的只读 clock query、现有 oracle/digest 工具和普通 CSV 解析器。没有其他进程时只允许最多 3 秒利用率残留等待；出现 foreign GPU、超时、遥测异常或 pass 超限时只终止自己的进程组，保留失败证据，不覆盖或自动重试。NCU 使用自身 base-clock control，遥测会保留该变化；不能仅凭无 GPU app 自动证明没有 CPU 调频脚本，外部任务结束/暂停的确认仍必需。

输出独立 `combo_counter_runs`，不改旧已完成结果。之后如需再次尝试，必须先审查失败原因并指定新的目录。
