# 晚窗口 timeline：独立采集、时钟门槛与图注

状态：**CPU 准备完成，runtime pending**。没有启动 GPU、远端编译或 NCU。当前外部频率实验必须先结束，或由用户暂停；不能在其运行期间采集后仅换一个标签作为正式扰动数据。

## 文件与兼容

新运行器是 `run_timeline_late.py`，新分析器是 `analyze_timeline_late.py`。原来的 `run_timeline.py / analyze_timeline.py`、early-window JSON 与图全部保留。

旧分析器在 import 时读取并写入固定文件，而且把 tile 范围写成 8–23、arm 写成 `probe_w1`，因此不能直接导入或让它读取新的晚窗口数据。新分析器从每次输出的 `TL2,META` 获取 first/count，兼容相同的 STAMP/SMID/RESCALE 数组格式。它只读取旧 `timeline_summary.json` 作为单独的 early-window 背景，不合并其采样，也不复用旧的 10.03% 扰动数值。

晚窗口 build manifest 的真实文件名为 `timeline_late_build/build_manifest.json`，状态为 `COMPILED_RUNTIME_PENDING`。两个 arm 是 `probe_w1_tile128` 与 `probe_w1_tile1024`，各采 16 个 KV tile、每角色 1 个 warp 的 lane 0。可执行文件分别在 `/tmp/b300_fa_timeline_late_20261201/<arm>/probe_w1`。baseline 取原 `timeline_build/build_manifest.json` 的 `disabled`，要求 `disabled_native_words_identical` 和 baseline 的 `native_all_functions_identical` 为真。

运行前逐一核对 executable SHA，并以 CPU cuobjdump 导出所有函数，核对 build manifest 的完整机器字摘要。**不使用 NCU 检查 timer probe 的运行模块**，也不把静态机器码检查称为 runtime 模块身份验证。JIT 环境保持正常，避免禁止 torch 准备阶段所需的 fallback。

默认新数据目录为 `timeline_late_runs`，默认分析目录为 `timeline_late_analysis`；两者存在时拒绝覆盖。中断后保留所有文件，用新目录开展新的完整系列。

## 正确性、采样范围与运行数量

| 阶段 | Shape 与 arm | 检查 |
|---|---|---|
| 小 shape golden | H16，S129、8193；disabled 与两个晚窗口，共 6 次 | O/LSE golden、有限性与相同输出摘要；这两个长度不会进入任何晚窗口采样分支 |
| 活跃 tile128 golden | H16，S18433；disabled/tile128，共 2 次 | 完整覆盖 steady tiles 128–143，golden 与摘要相同；最后 residual tile 是 144 |
| 大 shape 活跃采样 | H16，S170100；disabled 与两个晚窗口，共 3 次 | 两个窗口所有角色/slot/条件 flag 完整，与 native 的 O/LSE 摘要相同；不运行 S170100 的 full golden |
| NSYS 扰动系列 | H16，S170100；每个窗口分别 disabled/probe/probe/disabled，共 8 次 | 每进程预热 10 次、正式测量 10 次，只取主核 GPU span；所有输出匹配上述 native 大 shape 摘要 |

合计 19 个测量进程。tile1024 窗口在 S170100 的验证是**与 native 输出摘要一致**，不是该大 shape 的独立完整 golden。每个窗口分别用自己相邻的 ABBA baseline 估计扰动，不能跨窗口混用 baseline。

数组在每次 kernel launch 中覆盖，因此日志是最后一次 launch 的局部轨迹；不是 10 次计时样本的平均流水图。host 已按最后一次 correction flag 抑制先前 warmup 留下的条件 rescale 时间戳。运行器另外核对每个 sampled tile 的 flag、条件 slot 6/7 和角色覆盖。

## 外部任务与时钟控制

默认仅打印计划。`--run` 还必须有 `--exclusive-clock-window-confirmed` 与非空 `--clock-window-note`，由 root 在确认外部频率任务已结束/暂停之后设置；这不是自动暂停别人任务的功能。

全系列开始时保存 clock/power/performance 状态；每次运行前后和监控期间记录 clocks.applications.graphics、clocks.applications.memory、enforced.power.limit，以及原有 SM/MEM 时钟、功率、温度与 GPU 任务遥测。配置字段改变、出现其他 GPU 任务、超时或异常会结束**自己的进程组**并写 `timeline_stopped.json`。这组 partial 证据明确隔离，分析器遇到 stopped 文件直接拒绝生成正式结果。不会自动排队、重试或停止外部任务。

这些 query 不完整暴露 locked SM clock range，也不能单靠 GPU process 列表发现所有 CPU 调频脚本，因此人工确认整组独占时钟窗口仍是必要条件。分析器把每个进程中 utilization≥50% 的 SM/MEM 时钟与功率范围列出供复查；这些样本包括准备阶段，不等同于主核硬件计数。只有 root 复查确认同批 baseline/probe 处于一致时钟和功耗状态后，才给分析器加 `--clock-telemetry-reviewed`。未复查时图注明确 pending，不能引用为正式探针扰动估计。

命令示例仅供之后调度，本次没有执行：

```bash
python3 run_timeline_late.py

# 仅在外部调频任务已结束/用户已暂停，且整组测试窗口确认后：
python3 run_timeline_late.py --run --exclusive-clock-window-confirmed \
  --clock-window-note '填写实际已确认的时钟独占条件'

# CPU 分析计划：
python3 analyze_timeline_late.py

# 完整采集且时钟记录审核后，创建新分析目录：
python3 analyze_timeline_late.py --write --clock-telemetry-reviewed
```

## 图注与结论边界

所有新流水图均应明确下列事项；旧图在引用时也应补充，不能把旧图的标题当作完整证据范围。

1. **QK/PV 的蓝色条是提交侧程序区间，不是异步 MMA 的执行起止，也不是 Tensor Core 利用率。** TMA issue 同理不是 HBM 传输完成时间。
2. **显示同一窗口 ABBA 实测的整体扰动，使用该窗口自己的数值。** 旧 tiles 8–23 的 S170100 探针曾使主核最优时延增加约 10.03%；这个比例不能预填到 128–143 或 1024–1039。采样导致的排程变化使区间不能直接当 native 组件成本。
3. **窗口、CTA、head、warp 和 launch 范围都要写清。** 当前是 CTA peer 0/1、head 0、batch 0，每角色 1 个 warp 的 lane 0，最后一次 launch。peer 0/1 是 cluster 内编号，图中另列真实 SM ID，不称为 GPU 的 SM0/SM1。
4. **early window 8–23 的 correction 触发率不能代表全序列。** 三个窗口是独立运行，不能拼成连续时间轴，也不能对三个局部比例简单平均得到全 kernel 的触发率。晚窗口可以检验“早期较高触发率可能不具代表性”这一疑问，但仍是稀疏采样。
5. **0 ns 表示分辨率内未解析，不表示硬件零延迟。** JSON 保存零间隔计数；图不画零宽条。时间戳正差的 GCD 只是这一组数据的采样网格诊断，不是完整 globaltimer 标定。
6. **Loader 领先只描述 issue 进度。** 前沿估算排除无法看到未来 issue 的窗口边界；“已提交领先几个 tile”不等于那些 tile 已从 HBM 到达。K/V empty-slot 等待是流水反压证据，不能独自归因 HBM 带宽不足。
7. **PV 先等 O、后等 P。** O wait 大于 P wait 不能独自证明 correction 是唯一瓶颈；先发生的等待可能遮住后面的生产工作。O correction 时刻与上一 PV、当前统计量、下一次 O release 的依赖仍需结合代码理解。
8. **不单独解释 exp hook 区间。** 本轮没有核实实际编译 SASS 中 exp timer 相对所有相关指令的位置；分析器不输出单独 exp 耗时。

新分析输出包括每个窗口的 PNG/SVG、`timeline_late_summary.json`、逐 trace 阶段分布、条件 rescale 比例、带边界标记的 loader issue 进度、主核扰动和时钟审核状态。任何 native 瓶颈的定量归因仍要与未插桩受控消融及独立计数证据相互核对。
