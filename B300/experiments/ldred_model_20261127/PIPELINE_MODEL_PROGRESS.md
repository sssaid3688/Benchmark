# B300 MXFP8 FA：流水依赖图和新增校准

更新于 2026-11-28。优先要求的 LD.RED 消融已完成，主对照收益为 0.54%–1.40%，详见 `ABLATION_RESULTS.md`。本文是完整理论模型的工作记录；**尚未得到经过验证的紧上限**。

## 已核实的流水结构

工作单位仍采用 FAG 文档的“工作量 / 硬件吞吐”口径：两个 SM 合作计算 M256、N128、D128 的一个 KV tile；每 SM 为 8,388,608 FLOP。稠密 FP8 的 TC 服务需求为 QK 256 + PV 256 = **512 cycles**。

MMA 控制 warp 的第 k 轮先发出 QK(k)，再发出 PV(k−1)。S/P 深度为 2，O 只有一个物理缓冲。correction 的第 k 轮读取 stats(k)，等待 PV(k−1) 完成，处理 O 后释放给 PV(k)。stats 的 C 流水深度为 1；当前代码在等待 O 前就释放 C 槽。G0 提前发布 w(k)，G1 在本轮 P 发布后读取它，供下一轮使用。

```mermaid
flowchart LR
  Q[QK k] --> S[两组读取 S 并同步]
  S --> G[softmax 与 P 写回]
  G --> P[PV k：MMA 下一轮]
  S --> C[发布 stats k]
  C --> R[correction k]
  V[PV k−1 完成] --> R
  R -->|O 槽释放| P
  R -->|C 槽提前释放| N[G0 进入下一轮]
```

这些依赖有跨 1 轮、跨 2 轮的反馈，不能把一个 tile 的所有阶段延迟直接相加成稳态周期。

## 新完成的独立实验

### MMA 发出到 consumer 返回

`mma_ready_handoff.cu` 不含 FA 或 softmax 代码。两个 CTA、每 CTA 512 线程，leader 的 warp 12 发 MMA，1/4/8 个 consumer warp 等待完成。只比较同一 SM 的 clock；所有输出逐元素检查。24 个配置每个保留 354 个样本。

下面是 8 个 consumer warp 的最小组合跨度；这些配置的中位数相同。

| K32 指令数 | QK SS cycles | PV TS cycles |
|---:|---:|---:|
| 1 | 281 | 249 |
| 2 | 330 | 313 |
| 4 | 453 | 421 |
| 8 | 709 | 677 |

4→8 条指令均增加 256 cycles，再次支持 **64 cycles/K32 的服务速率**。4/8 条配置的组合截距分别为 SS 197、TS 165 cycles，但截距包含 producer 的准备、commit、consumer 退出路径和计时。SASS 中 start clock 到第一条 MMA 仍有准备指令，故不能把 197/165 当成纯硬件尾延迟。此前同 warp 提交并等待的 672/641 也不能直接移植成 consumer 交接延迟。

### TMEM store / wait / 源寄存器复用链

`tmem_store_probe.cu` 用 module-scope nounroll 的 PTX 生成并显式加载已审计 cubin。每轮保留一个 STTM，随后 wait::st 和源寄存器覆盖；最终逐元素检查写入值。64/256/1024 次循环的拟合均为线性。

| 宽度 | 1 warp cycles/轮 | 4 warp cycles/轮 | 8 warp cycles/轮 |
|---:|---:|---:|---:|
| x2 | 39 | 39 | 40 |
| x16 | 48 | 48 | 52 |
| x64 | 72 | 72 | 100 |

这些是含地址准备、WARPSYNC、循环、wait 和覆盖依赖的组合周期。当前循环的编码发射间隔合计 28 cycles；余量仍可能同时来自源寄存器读屏障与 wait 完成，不能直接命名为某一条指令的纯 latency。FA 的 P 写回为 x16，相关等待应保留在模型中。

## 角色扰动实验已完成

同一个探针二进制通过运行时配置选择 MMA、softmax 或 correction，并插入 clock 轮询。5 个配置的 S=8193 golden 检查通过，O/LSE 摘要均与 native 相同。14 个性能配置、正反两轮、每轮 10 次预热后测 10 次，共 280 个 GPU 样本；NCU base clock、单 pass。

零扰动探针相对 native 的最小 SM 周期变化为 **−0.418%**。下表按每配置 20 样本中的最小 SM 周期，与探针零扰动基线比较；属于同频诊断，不替代正式性能主结果。

| clock 阈值 | MMA 角色周期增幅 | softmax 角色周期增幅 | correction 角色周期增幅 |
|---:|---:|---:|---:|
| 64 | 3.01% | 6.08% | 4.41% |
| 128 | 6.03% | 10.19% | 7.87% |
| 256 | 12.65% | 17.79% | 12.63% |
| 512 | 20.53% | 35.35% | 25.91% |

**clock 轮询既增加等待，也占用发射槽和整数执行资源。** 阈值也不是精确的附加周期数。因此这张表只能说明当前实现对各角色额外工作的敏感性，不能直接提取纯延迟、反馈回路的迭代距离，或断言唯一瓶颈。探针与 native 的整数调度和寄存器分配也不同，零基线较接近并不等于二进制完全相同。

第一次 native 性能报告已完整采集且监控合格，解析器因单位字符串为 `ns` 而非 `nsecond` 退出。修正单位识别后恢复原报告，没有重跑并挑选更快的结果；证据见 `role_delay_parse_recovery.json`。

## 可复算的循环约束

`pipeline_cycle_bound.py` 从 native SASS 构造 794 个指令/TC 后端节点。边的定义是：

```
t(dst, k + iteration_distance) >= t(src, k) + cycles
```

编码 issue 间隔、独立 ready-check 61 cycles、SHFL 26 cycles、K32 服务 64 cycles 是已声明的输入；尚不能分离的 TMEM/交接成本默认取 0，保持乐观。score load 与 x2 stats load 使用不同参数。

程序将同轮 DAG 折叠，再求最大循环平均值，并输出每条边组成的证书。使用 100 个随机小图的全部简单环枚举进行交叉校验，同时检查 1 轮/2 轮反馈和错误的同轮循环，测试通过。算法验证只证明计算实现，不证明硬件模型完整。

零未知延迟下，决定回路仍为 MMA controller：**704 cycles/轮**。另外，发射工作量给出 leader SM 至少 631.5 cycles；若每个相关 SMSP 各承载一个 G0/G1/correction warp 且其中一个还承载 MMA，则最忙 scheduler 至少 **786 cycles**。后者保留静态 warp 分配假设。

由 786 得到的条件上限为同频 dense peak 的 512/786=65.14%，按标称 4.5 PFLOPS 归一化为 **2.931 PFLOPS**。这仍是宽松上限，不能据此判断实际优化余量，也不足以证明当前约 1.7 PFLOPS 已接近完整实现的极限。

## 调度优化器的结果与边界

为纳入同一个 SMSP 上几个角色的竞争，另实现了有限窗口约束优化模型 `pipeline_issue_solver.py`。它约束 instruction issue、FP32/ALU/XU 的条件发射间隔，以及上述流水依赖；没有读取完整 FA 的时延。

4 个迭代窗口、45 秒求解得到可行跨度 4597 cycles，即窗口平均 1149.25 cycles，但优化器证明的下界只有 2817/4=704.25 cycles。**1149.25 是一个可行调度的结果，不是已证明的最小周期，不能拿它计算“理论算力上限”。** 初始和末尾状态、未知硬件成本以及实际调度策略也仍需处理。输出明确区分可行解与 lower bound。

当前剩余工作是分离组合校准的可迁移参数，并把资源竞争与反馈回路联合约束收紧；不能通过调参去匹配完整 FA 的实测周期。所有失败或尚未验证的推断均单独标记，包括旧 TMEM 单延迟模型和探索性参数扫描。

## 对编码等待假设的独立检查

`predicated_issue_probe.cu` 的同一内核接收运行时 flag，控制 64 条 FFMA 的 P 谓词。全部输出逐元素检查；SASS 中 64 条谓词 FFMA 和一个循环回边均保留，未变成跳过整个循环的分支。

4-warp 配置中，flag=0 和 flag=1 的 64/256/1024 轮测量分别拟合出完全相同的 **263 cycles/轮，截距 207，R²=1**；8-warp 两臂约为 264 cycles/轮。1-warp 的最短配置有一次低负载扰动，原始点保留，结论采用有严格线性对照的 4-warp 数据。

64 条目标指令的编码 stall 是 61×4 + 3×1，整轮编码间隔合计 259；实测 263 表明还有未纳入的 4 cycles，而谓词全关没有把该链变成每条 1 cycle。这支持把编码间隔作为**普通 P 谓词**路径的条件下界；不证明编码求和就是精确周期。

另尝试生成 uniform UP 谓词的整数控制，但编译器生成了普通 `@P0 IADD3`。审计按预期拒绝了它，未运行 GPU 测量；不能把这个失败构建当成 UP 验证。相应假设继续明确保留。


## 双 CTA 返回 leader 的独立检查

真实 PipelineS/P-ready 的 quorum 是 512 次线程到达（两侧各 8 warp），PipelineO/O-empty 为 256 次（两侧各 4 warp）。两者通过 `umma_arrive_2x1SM_sm0` 汇总至 leader；C/max 交接在 CTA 内。现在模型分别提供 local-role 与 cluster-return 参数，未分离的单向成本仍默认为 0。

新增 `cluster_return_probe.cu` 使用同一个二进制、运行时切换本地 / 远端 / 双侧 producer。leader warp 12 发 go，producer 收到后执行与 FA 相同的 SM0 到达操作，leader 等待完成后读 clock；始末都在 leader SM。每个配置检查全部 1024 个线程的到达次数，并保留 354 个样本，共 27 配置。SASS 审计保留 4 个时钟读取、2 个 go arrival、1 个 return arrival、4 个 wait 指令。首次审计因谓词前缀识别错误而退出，未启动 GPU；修正解析后原二进制未重编译，try0 有效。

预等待 512 和 2048 cycles 得到相同的 min/median/P90：

| 每侧 producer warp 数 | 仅本地往返 cycles | 仅远端往返 cycles | 双侧往返 cycles |
|---:|---:|---:|---:|
| 1 | 232 | 256 | 256 |
| 4 | 237 | 262 | 262 |
| 8 | 249 | 273 | 273 |

远端相对本地增加 24–25 cycles；双侧相对远端单侧没有额外增加。这只约束本实验的完整 go→producer→leader 往返及差值，**不能除以二得到单向延迟，也不能将 273 当成 FA 的 P-ready 延迟**。短预等待 128 的原始分布同样保留，未挑选删除。实验不支持把“远端比本地多出的成本”解释为主要差距；完整交接仍需与本地控制、等待和调度分离。

## score-load barrier 相邻阶段的约束求解

`softmax_phase_bound.py` 单独取 BAR(k) 返回到 BAR(k+1) 到齐之间的两个 softmax 组：557 条指令、570 条边，其他角色和未识别延迟均乐观省略。45 秒资源约束求解证明下界 **716 cycles**，并找到经逐边 / 资源非重叠检查的 **762 cycles 可行调度**；初始贪心调度为 855。

762 仍不是已证明的最小周期。它小于现有整体 issue 下界 786，因此即使将这个零未知成本的子问题求到最优，也不能进一步抬高当前整体下界。后续应处理尚未校准的完整依赖与交接，而不是拿 855 或 762 当成理论串行瓶颈。当前仍没有证据证明实测已接近完整理论上限。


## 调度分区竞争的独立验证

`warp_partition_probe.cu` 的同一二进制仅通过运行时 mask 改变活动 warp。每个活动线程有 8 条独立 FP32 累加链，每轮共 64 条 FFMA；SASS 保留 64 条目标指令、一个循环回边，无循环内 spill。512 线程、179632 字节动态 shared，与 FA 的 CTA 大小及 shared 占用一致。128/512/2048 轮、正反顺序测量；所有线程的 8 个输出都精确检查，inactive 线程同样检查。

| 活动 warp | 每轮组合周期斜率 |
|---|---:|
| 单个 0 / 4 / 8 / 12 | 76 |
| 0 与 4、8、12 中任一个 | 134 |
| 0 与其余任一个 | 约 76 |
| 0、1、2、3 | 76 |
| 0、4、8、12 或 1、5、9、13 | 269.08–270.32 |

两个方向的配对斜率均为 134，R²=1；非同余配对除一项 75.99944 外均为 76。四个同余 warp 有少量调度波动，完整残差保留。记录的 physical warp ID 为 `[2,3,0,1,6,7,4,5,10,11,8,9,14,15,12,13]`，因此没有把 CTA 逻辑 warp ID 与硬件 warp ID 当作相同值。

这支持逻辑 warp index 模 4 的共享资源分类，强化了 786-cycle 条件 issue 下界的依据；但该算术实验不能单独分离 issue 和 FP32 执行端口，也没有复制 native 的动态寄存器分配，故继续保留迁移假设。它不证明 issue 是真实最大瓶颈。

## 首次 try_wait 不等于立即失败

检查 native SASS 发现首次 PHASECHK 之外还有 out-of-line wait 路径，曾怀疑迟到的 producer 会让每个 tile 额外经过一次完整重试。新增 `gate_retry_probe.cu` 对首次 `try_wait` 的布尔结果进行物化，并在结果的 global store 之后读中间 clock；人工检查 SASS 的 predicate scoreboard、SEL、STG、clock 依赖，确认中间 clock 不能提前到结果之前。

该探针的阻塞 wait 又被编译器增加了自己的 fast check，所以完整探针不是 native FA 的逐指令副本。只使用首次检查结果及其是否先于 producer 到达的证据，**不将完整探针时长作为 FA 的 handoff 参数**。

| producer 预延迟 cycles | 首次结果（1/4/8 consumer warp） | 首次结果物化是否早于 arrive |
|---:|---|---|
| 已 ready | 全部 true | 不适用 |
| 128 | 全部 true | 否 |
| 512 | 全部 true | 否 |
| 2048 | 全部 true | 否 |
| 8192 | 全部 false | 是 |

因此，在测试覆盖的短等待范围内，第一次 `try_wait` 自身阻塞并等到完成；不能给每次交接再固定加一轮“失败重试”。8192 配置出现约 7811–7824 cycles 的首次检查组合跨度，表明有超时分支，但该阈值不能视为所有时钟状态下固定的硬件 cycles。

这与 NVIDIA 对 potentially blocking `mbarrier.try_wait` 的说明一致：可等到 phase 完成，也可受实现相关的等待期限影响提前返回。来源：[NVIDIA PTX ISA 9.2，mbarrier.test_wait / mbarrier.try_wait](https://docs.nvidia.com/cuda/pdf/ptx_isa_9.2.pdf)。15 配置所有时间戳顺序、各 lane 返回值及 ready 对照检查通过；原始结果见 `gate_retry_try0.summary.json`。

## 闭合周期资源模型

新增 `pipeline_modulo_solver.py` 将同一周期内所有指令的 issue 相位设为互异，并对 ALU/FP32/XU 端口建立跨周期边界的资源占用约束，避免有限窗口末端自由状态造成的解释歧义。它仍使用未知延迟为 0 的乐观参数，没有读取 FA 时间。

在 T=1024 cycles 时找到逐边及跨周期资源检查通过的可行调度。求解器返回 `OPTIMAL` 是因为本次只求固定 T 的可行性，**不表示 1024 是最小周期**。T=786 的 50 秒和 T=900 的 40 秒均返回 UNKNOWN，不能解释为不可行，也不能用来抬高下界。当前只能说这个乐观周期模型有已证 786 的 issue 下界和 1024 的可行调度；这不是实际 GPU 的性能上下界。
