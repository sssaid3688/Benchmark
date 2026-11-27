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


## MMA 计时边界的单项修改与已加载指令核对

原 `mma_ready_handoff` 的起始 clock 后还执行 CTA ID、barrier 地址和描述符准备；不能把组合截距直接当成 completion tail。新增 `prepare_mma_boundary.py` 对**独立微基准副本**移动这一条原始 clock：将它放到第一条 MMA 紧前，其他计算指令的相对顺序、位编码、MMA 的 PC、函数大小及文件其他字节保持不变。没有修改生产 FA 或 A/B/C 消融二进制。

审计逐项确认：移动区间不使用 clock 的目标寄存器；没有进入区间内部的分支；native text relocation 为空；运行时 instruction-offset 元数据没有指向移动区间。debug 行号映射不再用于解释这段代码。CUDA 文件中的 Mercury IR 未修改，因此进一步用 NCU 核对了 **8 个实际加载内核**的移动区间与第一条 MMA，全部匹配，排除了驱动走另一份代码的可能。主测量使用未被 NCU profile 的 try0；NCU 的 5-pass 数据仅用于已加载指令核对。

24 个配置、每个 354 样本，全部 C 逐元素正确。每个配置均用 1 和 8 条 K32 MMA 拟合，再以 2 和 4 条作为未参与拟合的尺寸；所有 held-out 最小跨度残差为 0 cycles。

| 等待 consumer warp 数 | SS：起点到最后 consumer clock | TS：起点到最后 consumer clock |
|---:|---|---|
| 1 | 64 × K32条数 + 145 | 64 × K32条数 + 113 |
| 4 | 64 × K32条数 + 150 | 64 × K32条数 + 118 |
| 8 | 64 × K32条数 + 159 | 64 × K32条数 + 127 |

每条 MMA 的服务周期再次得到 64。新起始 clock 到首条 MMA 的编码间隔为 1；consumer wait 返回的分支到末尾 clock 为 branch 5 + BSYNC 5。在同 SM clock 偏移相消、独立测试中的编码间隔可迁移的条件下，1-consumer 的**服务完成到 wait 返回组合 tail**为 SS **134**、TS **102 cycles**；它们包含启动、完成、commit/通知等，**不是纯 Tensor Core latency**。4/8 consumers 的额外 fanout/issue 延迟不纳入乐观的单 consumer 参数。

数据和证书：`mma_boundary_patch_audit.json`、`mma_boundary_try0.summary.json`、`mma_boundary_model.json`。首次准备审计误把 Mercury relocation 一起匹配，修正为精确 native section 名后通过；未在失败审计后启动 GPU。NCU source CSV 的重复 metric-page header 和 tmem 操作数显示格式也单独处理，没有重测或挑选样本。

## packed FMA 与 max 的混合执行容量

原模型把 XU、FP32、ALU 分别约束，尚未证明三者的吞吐可同时达到。`port_overlap_probe.cu` 每个 SMSP 放一个 A-group warp 和一个 B-group warp；同一二进制、同一显式加载 cubin，运行时 mask 控制只运行 A、只运行 B 或两者一起。EX2 每轮 64 条，FFMA2/MAX3 每轮 128 条，均为 8 条独立链；各自理想服务需求约 256 cycles。512 threads、179632 动态 shared，128/512/2048 轮，正反顺序，所有线程的最终值检查通过，本次最大数值误差为 0。

| 指令组合 | A 单独 cycles/轮 | B 单独 cycles/轮 | 同时 cycles/轮 |
|---|---:|---:|---:|
| EX2 + FFMA2 | 265.99–266.01 | 265.03–265.06 | 270.90–271.29 |
| EX2 + MAX3 | 265.99–266.01 | 289.95–289.96 | 292.92–293.24 |
| FFMA2 + MAX3 | 289.98–290.02 | 289.99–290.07 | **512.90–513.28** |

同一指令在不同 pair 内的编码调度不同，所以不跨 pair 比较其单独数字。每行的 mask 三种情况共享同一个已编译 kernel，才能作为混合执行对照。单组的 266/290 包含循环与编码等待；两组并行时可隐藏部分这些开销，不能简单把两个单组数字相加。

结果支持 EX2 与另外两类的明显重叠，但否定 FFMA2/MAX3 完全独立的假设：联合服务接近 256+256=512，而不是约 290。它支持共享的执行/派发容量约束，尚不单凭这个实验命名具体物理端口。

编译器对 EX2/FFMA2 的 FMA 路径进行首轮 peeling：128 条在首轮块、128 条在 N−1 循环中。最初严格静态条数检查因此拒绝，未启动 GPU。随后保留 rolled PTX/cubin，审核首轮及回边，并用 NCU 在 128 轮、两组均启用时逐项汇总**实际执行**目标指令：EX2=32768 warp instructions，FFMA2/MAX3 各为 65536，三种组合全部与理论工作量相符。profile 时间不参与拟合。证据见 `port_overlap_audit.json`、`port_overlap_loaded_audit.json`、`port_overlap_try0.fit.json`。

## 模型纳入这些结果后的边界

周期模型增加可选 packed/max 共用容量约束，并保留原 FP32/ALU 各自约束；从 FFMA2/MAX3 外推至同类 packed 运算与 max 是明确的迁移假设，**没有顺带假定 FP8 conversion 也与 packed FMA 共用这一容量**。

采用 SS tail=134、TS tail=102 后，纯依赖图的最大循环均值仍为 704；增加 mixed packed/max 资源后，T=1024 仍找到逐边和周期资源检查通过的可行调度。这不能把 1024 变成已证明的最小周期或实际性能上限，但已排除两种不当处理：不能把 MMA 准备开销重复算进 tail，也不能把 packed FMA 与 max 当成完全独立资源。

完整模型仍未收敛。下一项值得检查的是实际交替 SS/TS 与 S/P 物理地址复用产生的硬件读写依赖；目前的 MMA 服务和 tail 测试均为同类 MMA 序列，尚未验证这种交替与复用条件。其余未识别的 TMEM result 与单向交接成本继续明确保留，不能用 FA 时间拟合。

## SS/TS 交替验证与当前上限比较

已完成 `mma_mixed_probe.cu`：同一个二进制以运行时 grouping=1/4/16/64 改变 SS/TS 分组，两个独立 accumulator、只读 TS 输入，不复用冲突地址。每种 grouping 的总 SS 和 TS 工作量相同；分组同时改变循环控制与描述符准备频率，因此它验证可见的服务吞吐，不能单独命名为纯模式切换 latency。512 threads、总 shared 179632 B（24588 static＋155044 dynamic）、39 registers；寄存器配置不等同 native FA。

每次 8 rounds，每 round 64/128/256/512 个 SS+TS K128 对，正反 grouping 顺序。每配置预热 10 次、保留 10 样本；32 配置共 320 个保留样本。所有启动都逐元素检查两个 accumulator 的全部 65536 个输出，期望值 rounds×tiles×128，全部通过。用 64、512 两端推算服务斜率，128、256 留作检验。

八个斜率为 **511.9980–512.0000 cycles/SS+TS 对**；留出残差不超过 0.375 cycles/round。grouping=1 的正反顺序斜率均精确为 512。这排除了在本独立、无地址冲突配置下，逐 tile 切换 SS/TS 本身产生显著可见吞吐损失；不能据此排除真实 FA 的同步与复用约束。

NCU SourceCounters 核验实际加载代码：grouping=1 和 64、rounds=8、tiles=64 均有 4 条 SS 和 4 条 TS，每条实际执行 512 次，每类合计 2048 warp instructions，和请求的工作量完全一致。profile 时间不参与斜率。SASS 两条目标循环回边均保留，无计时段 local spill；初次 parser 未识别 `BRA.U UPx, target`，审计在 GPU 启动前拒绝，修正 parser 后二进制未重编译。

最初编译遇到全局别名 `C` 与 cute::C 同名，随后非模板 kernel 的默认架构组合还生成了不支持目标指令的 sm_103 路径；均在 GPU 启动前失败。最终使用明确的 `-gencode arch=compute_103a,code=sm_103a` 和 `--expt-relaxed-constexpr`，构建命令与日志保留。

此前拟议的无等待 S/P alias 微基准没有启动。[PTX 9.0 §9.7.16.6.2](https://docs.nvidia.com/cuda/archive/13.0.0/parallel-thread-execution/index.html#tcgen05-pipelined-instructions) 对自动流水顺序要求同 CTA group、accumulator 和 shape；拟议的不同 accumulator 读写复用不能直接套用该保证。缺少完整同步证明时，即使恒定输入检查通过，也不能据此接受该微基准。这是对实验设计的拒绝，不是宣称生产 FA 已发现精度错误。

新增 `THEORETICAL_CEILING.md` 和 `ceiling_comparison.py/json` 集中列出 512/416/704/786 的来源和当前性能比例。条件 786 上限仍为同频 dense 的 65.14%；主性能相对标称口径 2.931 PF 上限为 58.56%–59.65%。更受控的 base-clock 交叉比较为 61.28%–61.49%。这些比值只衡量当前宽松上限，不能将尚未解释的差距自动视为可优化空间。完整紧模型仍未收敛。


## Latest checkpoint: TMEM completion, local handoff, load/wait audit (2026-11-28)

- PROGRESS, goal remains active. No GPU job/controller running. PID1814189 checked again: absent; compute-apps empty, never terminated by us.
- Six TMEM kernels: clock-before-load rotation then end-clock scoreboard control, early/wait pair differs exactly6 bytes. All outputs checked; loaded SASS positions and counts checked. Wait min spans12/29/27/43/47/43 vs early3/3/3/3/5/5. Conditional latencies11/28/26/42/46/42. Native-style first-no-writebar/last-only completion control still mode4 span47 at1/4/8warps. Old failed throughput fit stays rejected; no new global initiation interval inferred.
- Local handoff exact boundary: producer span2; total44/50/58 for1/4/8 consumers atdelay128/512/2048; conditional optimistic local arrival->readybranch38. Delay8192 separately retries. Loaded SASS audited. No cross-SM clock subtraction.
- pipeline_cycle_bound adds first-score-load->both-results edge46. New independent parameters stats11/load28/pair46/local38 plusSS134/TS102: recurrence704 remains. 1024 modulo schedule feasible, notminimum. Four mathematical tests PASS after changes.
- Load warp actualunrolled steady bodye340:f900=348instructions/4KV=87. Totalleaderissue2613/4=653.25; schedulerload667 vscriticalMMA786. Updated issue_resource_bound. NCU fixedcounts7064960=21280*1328/4 corroborate unroll; local spills execute, but no load latency inferred.
- IMPORTANT: suspected native test_wait mismatch REJECTED by actual overload audit. PipelineUmmaAsync forwards state+token ->PipelineAsync three-arg wait ->ClusterBarrier::wait ->PTXtry_wait0x989680. Unused private two-arg overload uses test_wait but isn't called. Ready61 is not invalidated by this hypothesis.
- NCU source first-false fractions stats100%,O30.0166%,QK18.8738% belong to profiled replay ONLY. Source counters mostly software SASS patching (NVIDIA official guide); synchronization-sensitive branch frequencies cannot be combined with uninstrumented timing to infer retry latency. Data-dependent rescale9.894% diagnostic. Do not claim these wait frequencies are normal native execution. Static loaded instructions/fixed tilework remain useful audit evidence.
- New detailed Chinese TMEM_HANDOFF_CALIBRATION.md; THEORETICAL_CEILING.md updated. All previous “normalFAwait<2048=>firstdominates” extrapolations are unsupported; preserve isolated probe result only.
- Next meaningful work: independent closed-loop cluster return/competition constraints or exact joint issue/dependency lowerbound. Full maximum bottleneck not proved; no force-fitting. Check gitlog/backupmanifest for checkpoint hash. Do notstage unrelated cutlass typechange.


## Latest checkpoint: closed TC return and operand-read release (2026-11-28)

- PROGRESS after754e2be7f. No blocker. All GPU runs and CPU solvers terminal; localSCP98632terminal. Goal NOT complete; tight maximum bottleneck still unproved.
- mma_return validtry0:72configs x472samples, all accumulators and1024lane arrivalcounts checked eachlaunch. Runtime local/peer/both quorum,512threads179632totalshared,24regs. K128 SS local/peer/both1consumer458/479/479,4consumer464/484/484,8consumer473/494/494. TS426/447/447,432/452/452,441/462/462. Remoteincrement20–21cycles in samebinary. Closedloopincludesallcomponents; do not add it to componenttails. Endpointaffinefit is NOT exact (maxheldout~1.143); keep direct4command results instead.
- Firstlane==0prototype patch rejectedPRE GPU dueptxasELECTbackedgeinsideclockregion. Switchedtoelect_one_sync withelectedpredicate retainedforoutput;8kernelstartrotationsaudited. NCUprofileinstance13foreachkernel(mode2consumers1) loadednativeprefixmatches,eachMMA128executions,return256warp/8192predicatedthreads. audit_mma_return_counts.py handlesplainLDTM (notonlyLDTM.dot); initialparsererror wasCPUonly, noGPUrerun.
- Newmma_operand_probe8kernels andcp_operand_probe1kernel. Startclockmovedimmediatelybeforetarget;secondclockBEFOREcommit,fullTC+quorumcompletionstillafterward. early/waitpairs differONLYendclockreadscoreboardbit:8bytesMMA/1bytecp. Alloutputs/arrivalcounts checked, actualloadedSASS andtargetcounts128verified. SingleMMA SS/TS early3/wait16 =>conditionaloperandreadrelease15;singleUTCCPearly3/wait13=>12.472samplesmin=median=p90. CPonecopypercompletedround(nooverlappingWAW).
- BurstMMA waitspansSS1/2/4/8=16/23/51/70;TS16/23/37/69. TS7cyclefrontendcandidatefitsn1/2/4butfailsn8by4; DO NOTclaimuniversal7orconstant15forbursts. Acceptsingle-command15/12onlyasoptimisticlowerparams.
- pipeline_cycle_bound handlesreadscoreboardedges. Copyalternativepairs29a0/29b0and2f10/2f20 useEARLIERpossibleissuer,avoidassuminglastpredicatedcopyactive. Controller470+234+49+14=767,independentlinearandmaxcyclegraphagree. Graph794nodes854edges. T1024moduloports/couplingstillFEASIBLE1.464s,notminimum. Allold704referenceshistorical;current767.
- Updatedsoftmax_phase_bound allowsnewTMEM28/pair46/local38+coupledpacked/max. 45sbound776,feasible826,greedy932,557nodes574edges. Only776isprovenconditionalLB;826notceiling. Stillbelowissue786;2.931nominalPF boundunchanged.
- operand_read_sensitivity.json isUNVALIDATEDhypothesissweep,notamodelinput. Actualreadparamsareoperand_read_model.json. NewREAD_RELEASE_AND_RETURN.md andTHEORETICAL_CEILING.md summarize.
- Nextpriorities: nativeTMEMstore/fence completion,last-arrivingnamedbarrierrelease,andcleanmultiwarpTMEMthroughput/queueing. Currentstore_wait_result/named_tail/cluster_returnremain0optimistic;lastclosedreturncannotbesplitarbitrarily. OldTMEMmodel30/28/44,II18/24failedholdout staysrejected. Moreoptimizerretrieswithsamezero-unknownmodel are lowvalue. Needjointresource/recurrenceboundwithvalidatedmissinglatencies; neverfitFAcycles.


## 2026-11-28：TMEM stream 与 deferred-barrier 边界校验

新增 `TMEM_STREAM_AND_DEFERRED_BARRIER.md`。72 个 stream 配置全部数据正确，NCU 实际循环计数匹配；原生 stride64 的两条 LD.RED 循环在 1/2/4/8 warp 时为 76/76/76/80 cycles，256 次留出均精确通过。它含 WARPSYNC、R2UR、FADD 和循环控制，不作为纯 TMEM 服务周期。

直接在 deferred BAR 后取 clock 的测法被否决：实际加载 SASS 已确认，早到 warp 的结束 clock 可早于 leader 到达；read-scoreboard wait、LDC issue 边界未通过完成校验，LDS 改版未通过数据校验。原生 BAR 后的 BRA.U gating 仍未验证。

当前模型默认删除四条即时 barrier 汇合边，854→850 edges，recurrence 仍为 767，issue 条件界仍为 786。旧 softmax phase 的 776-cycle 界暂时撤出已接受结果；旧 T1024 可行调度在新图上逐边复核仍成立，没有重新求解。四个数学测试通过。生产 FA 未改。完整瓶颈与紧上限尚未收敛，目标保持 active。


## 2026-11-28：scale copy 与 native branch 验证

详见 `COPY_BRANCH_EVIDENCE.md`。CP 目的地从未使用位置改成 SFB，主要配置增加 9–10 cycles；没有出现数百 cycles 的额外等待。已验证 BRA.U 两条路径都阻塞后继指令，模型用 BAR→后继的零延迟边替代未经验证的 BAR→branch 假设。独立原生前向分支序列给出短距离跳转 10 cycles/branch；将其条件外推到 native 前向 BRA.U 后，控制链 772 cycles、phase 已证下界 779 cycles，仍未超过整体 issue 条件下界 786。完整理论模型仍未收敛，不能认定当前性能已接近紧上限。
