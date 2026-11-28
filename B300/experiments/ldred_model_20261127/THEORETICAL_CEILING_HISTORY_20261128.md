# B300 MXFP8 FA：理论 cycles、条件上限与实测对比

最新调度探针：312 配置、6240 次运行确认 clock 的 stall4/yield 对照能改变多 warp trace，而 NOP 对照没有复现同样大的变化。尚不能确定通用优先级规则，也没有接受新的 FA 周期常数；理论数值仍为 803.333。见 `SCHEDULER_CLOCK_CONTROLS.md`。

最新原生迁移对照：仅清除 steady softmax 的 27 个 FFMA2 复用位，H16/S170100 时延增加 0.528%，基础频率对照为 0.505%；全部精度检查通过，四份 NCU 模块完整机器码含控制位均匹配。旧独立探针的大幅 yield/reuse 差异不能直接移植为 FA 固定开销，理论数值不变。见 `NATIVE_REUSE_TRANSFER.md`。

最新机制检查：当前选定的资源窗口算子已在 **803.333 cycles/KV** 收敛，35,192 个窗口由独立算法复核。新增 234 个 GPU 配置表明，转换＋FMA 探针的约 81–83-cycle yield 差异在关闭 FMA 操作数复用后缩小到约 ±2 cycles。仅模拟“下一周期排除”的调度模型已被独立对照排除，不能将其 1018–1161-cycle 候选时序作为理论值。没有添加新的 FA 延迟常数，数值上限不变。见 `DISPATCH_COUPLING_AND_FIXED_POINT.md`。

**最新有效结论：条件下界已由 786 提高到 803.333 cycles/KV。** 新的资源窗口归纳证明独立核验了 47,689 条约束，未读取 FA 实测时间。对应同频稠密 FP8 比例上限 63.7344%，标称 4.5 PFLOPS 归一化为 2.868050 PFLOPS。完整推导见 `PIPELINE_RESOURCE_WINDOWS.md`；当前比较数据以 `ceiling_comparison.json` 为准。实际最大瓶颈及上限紧度仍未证明。

450 个源位置/yield 独立配置现已完成，见 `FP8_DISPATCH_RESULTS.md`。下文保留此前模型的推导和数值作为历史证据，其中“等待 GPU”“整体仍为 786”及第 4–5 节旧上限比较已被上述新证书替代。

---


更新：2026-11-28。本文汇总目前可以独立推导和复核的部分，**不是已经收敛的完整性能预测**。优先要求的 LD.RED 消融已完成，收益为 0.54%–1.40%，见 `ABLATION_RESULTS.md`。

调度语义审计：独立单 warp 算术数据排除了 raw1 强制让出下一周期的假设。原生关键路径的 raw0 指令均已有至少 2-cycle 编码间隔，所以不能直接额外累加一个 yield 周期。FMA 源交换和 NOP 控制位对照已完成静态准备，仍等待 GPU 独占运行；候选调度结果不进入正式下界。见 `FP8_SOURCE_SWAP_AND_YIELD.md`。

最新补充：378 组源寄存器/复用对照及六组硬件计数检查通过。相同转换输入输出和执行工作量下，混合 FMA 的独立探针存在 460–615 cycles/loop 的差异；这些是探针实测，不能作为 FA 理论周期。单独清除复用位的结果没有支持预先提出的简单 C 槽逐出解释，因此没有添加通用转换延迟，正式 786-cycle 条件界不变。详见 `FP8_SOURCE_REUSE_CONTROLS.md`。

目前最大的已建立约束是 **786 cycles/稳态 KV tile 的条件 issue 下界**，高于 Tensor Core 的 512 cycles 和 MMA 控制串行链的 767 cycles。它约束当前代码最高达到同频稠密 FP8 峰值的 65.14%，但上限仍偏松；不能据此说“issue 就是实际最大瓶颈”，也不能说性能已接近完整理论极限。

最新补充：前向 BRA.U 的独立实验支持一个额外迁移假设，使控制链条件界为 772；校正后的 softmax phase 条件下界为 779，均未超过 786。新增 UTCBAR 读屏障参数 12 cycles 已加入，三条新边被已有依赖覆盖，循环界仍为 772。GPU 已经恢复，无需重启；失败的 NCU 配置保持禁用。写回 clock-only 探针未能确认完成边界，19-cycle 候选已撤出，未进入理论模型。详见 `RECOVERY_COMMIT_AND_STORE.md`。

新增写回发布链实验：54 个有效配置全部数据正确，原生首次失败分支计数为 0。单 producer 的局部 `STTM.x16 → wait::st → arrival → consumer wait branch` 组合值为 75 cycles，不能当作纯 store 延迟或多 CTA 通用参数。敏感性扫描中，加入这个量级的假设边仍未超过 772-cycle 控制循环；整体 786 条件界保持不变。详见 `TMEM_PUBLICATION_CHAIN.md`。

新增通知频率对照：每个 QK/PV 对附带 4 次 UTCBAR 时，24 组独立斜率均为 512 cycles/对，64/256 对留出点误差为 0。短流时延非单调，失败分支标记会改变其时序，因此截距未作为理论参数。该实验采用单 phase 累计通知和单 elected lane 最终等待，不能替代原生逐 tile、整 warp 的闭环。详见 `MMA_COMMIT_CAPACITY.md`。

最新等待参与线程复核：同二进制的 80 组配置全部通过黄金输出、barrier phase 和 active-mask 检查。整 warp 等待消除了单 lane 模式下四次通知对应的较大流尾时差；长流服务仍约 512 cycles/对，未新增每 tile 延迟参数。另将独立 EX2 14-cycle 结果延迟加入 32 条无条件 scoreboard 边，循环界仍为 772、softmax phase 下界仍为 779，整体仍为 786。详见 `WAIT_PARTICIPATION_AND_EX2.md`。

新增 loader 依赖复核：126 个独立配置全部通过，链长和循环次数的留出点验证了小工作集普通 `LDL.64` 的 30-cycle 条件结果参数。加入原生 loader 后，这些等待被已有间隔覆盖，内部循环界为 1033 cycles/四 KV，即 258.25 cycles/KV，未超过 786。TMA 完成及 slot 反馈仍未全部建模，不能据此排除完整 loader 瓶颈。详见 `LOADER_LOCAL_MEMORY.md`。

最新 TMA 与槽反馈补充：独立 TMA 单变量对照及计时间隔留出验证全部通过，条件最小读取边界为普通 13 / multicast 14 cycles；这不是搬运完成延迟。加入原生 loader 后为 1082/4 = 270.5 cycles/KV。六对 K/V 槽的 12-KV 超循环图明确包含“第 k 轮等待 V(k)，却计算 PV(k−1)”及 V(k−1)/K(k) 释放依赖，recurrence 仍为 772，整体仍为 786。数据完成及通知尾部继续按零放松，完整瓶颈仍未确认。详见 `TMA_READ_AND_SLOT_FEEDBACK.md`。

最新连续 scale-copy 与联合窗口补充：显式 tcgen05 跨线程 fence 的同二进制三模式实验通过全部校验和禁用 copy 的反向控制，48 配置及新长度验证均支持每对 512 cycles，没有新增 copy 附加服务参数。另把全部因果上处于 1/2/4 个 phase 窗口中的角色纳入联合调度，不要求单 tile 周期；当前可证明下界均为平均 779，仍低于 786。可行窗口不能当理论下界。详见 `COPY_STREAM_AND_FINITE_WINDOWS.md`。

最新转换资源补充：硬件 counter 差分确认 F2FP 计入 ALU，NCU 给出 0.5 warp 指令/SMSP/cycle，支持现有 2-cycle 吞吐约束。216 组混合配置通过数值检查；保持输入输出不变，仅将转换的第三源从 RZ 改为寄存器，与 packed FMA 同跑的独立探针慢 13.7%–14.0%，换回 RZ 后恢复。原生 FA 有 32/64 条转换读取独立寄存器 C，尚未形成通用竞争模型。假设追加共享资源得到的 810-cycle phase 界不是已接受参数；正式整体界仍为 786。详见 `FP8_RESOURCE_AND_OPERAND_CONTENTION.md`。

最新第三源与工作量补充：612 个新配置全部通过 golden 和同工作量的完整输出字节比较。只改第三源为与 A/B 不同的只读寄存器，与 packed FMA 同跑约 613 cycles/探针循环，RZ 对照约 462；FMA 全部改为保留调度的 NOP 后，差异基本消失。说明竞争依赖操作数与混合工作量，不能使用每条转换的固定附加延迟。正式整体界仍为 786，未用 FA 实测拟合参数。详见 `FP8_C_SOURCE_AND_WORK_RATIO.md`。

## 1. 统计单位与适用代码

参考 FAG 文档的“指令工作量除以资源吞吐”方法，再加入循环依赖。FAG 原文提取在 `reference_extract/BenchMark性能分析报告_二阶段.txt` 第 604 行起。旧 FA 文档从性能反推的 1428 cycles **没有作为参数使用**。

范围是 native LD.RED 变体的 ResidualMask 内核、非 masked 的稳态循环，B=1、等头数、D=128、2-SM、MXFP8 QK/PV。一个 cluster 的 tile 为 M=256、N=128，使用两个 SM；折算每 SM：

\[
F_{tile}=4\times128\times128\times128=8,388,608\ FLOP.
\]

8192/16384 对齐长度使用另一个 NoMask 模板，尚未将本报告的逐指令计数直接推广到该模板。

## 2. 理论周期从哪里来

| 约束 | 推导 | cycles/tile | 解释 |
|---|---|---:|---|
| 稠密 FP8 Tensor Core | 每 SM 8,388,608 FLOP ÷ 16,384 FLOP/cycle | 512 | QK 256＋PV 256，资源服务需求 |
| score 的原生 EX2 主体 | 128×128×26/32 ÷ 32 results/cycle | 416 | 不等于整个 softmax；其他 6/32 用多项式 |
| MMA 控制 warp 的循环链 | SASS 间隔 470＋ready-wait 234＋MMA 读屏障 49＋copy 读屏障 14 | 767 | 依赖独立 ready-check 标定和谓词发射假设 |
| leader SM 总发射量 | (4×284＋4×273＋4×23＋206＋87) ÷ 4 | 653.25 | 不依赖具体 warp 到 scheduler 的映射 |
| 最忙 scheduler 的发射量 | 284＋273＋23＋206 | **786** | 假设 warp 按模 4 共享 scheduler，每 cycle 最多发射一条 warp 指令 |

284、273、23、206 分别来自 g0 softmax、g1 softmax、max 未变时的 correction、MMA controller 的实际 SASS 稳态路径。另计 load warp 每 KV 平均 87 条指令（四 KV 展开共 348 条）；它所在 scheduler 的合计为 667，仍低于 MMA 所在 scheduler 的 786。省略额外轮询、O rescale、头尾和未识别等待，因此是乐观下界。独立同二进制 warp-mask 实验支持模 4 的资源共享分组；它未单独区分 issue 与 FP32 执行端口，也未完整证明 native 动态寄存器配置下的映射，故 786 保留“条件”二字。

不能将 512、416、767、786 相加。它们有重叠：资源约束先取最大值，循环依赖另由事件图处理。事件图包括 S/P 双缓冲、O 单缓冲、C 提前归还及两 softmax 组的 max 交接。deferred barrier 后的独立取时可以提前执行，所以不采用“BAR 后所有指令立即阻塞”。后续独立实验验证了原生 BRA.U 的后继会等待，当前只加入 BAR→分支后继的四条零延迟边。基础最大循环均值为 767；若把独立测得的 10-cycle 前向 BRA.U 成本外推至 native 的其他目标距离，则为 772。

## 3. 独立实验对模型的约束

- SS 和 TS 均为 64 cycles/K32；每个 K128 tile 为 256。最新同二进制混合实验中，QK/PV 逐对交替与每 64 个同类 tile 分组都约为 **512 cycles/对**。不能把“SS/TS 切换让 TC 吞吐减半”当作缺口解释。
- 将独立 MMA 微基准的起始 clock 移到第一条 MMA 紧前，实际加载 SASS 核验通过；服务完成到 consumer-ready 的乐观组合尾部为 SS 134、TS 102。它们包含通知等成本，不是纯 TC 延迟。
- EX2 可与 packed FMA 或 max 重叠；packed FMA 与 max 同时执行时出现共同容量限制。模型不能把这些资源全部视为独立。
- 首次 `mbarrier.try_wait` 可在 producer 迟到时直接阻塞到成功；不能人为给每个 tile 加一次完整的重试成本。
- 新增独立 TMEM 完成边界实验：x2 stats 返回 11、单 LD.RED x32 返回 28、连续两条 LD.RED x32 全部完成 46 cycles，均为有明确前提的孤立延迟。单普通 load x32 为 26、两条普通 x32 为 42。仅改变 end-clock 的等待控制位，完整数据校验通过；实际加载 SASS 已核对。旧的多 warp 吞吐模型仍因留出验证失败而不采用。新的固定地址、原生 stride64 读取循环在 1/2/4 warp 时为 76 cycles/轮，8 warp 为 80，独立长度验证通过；含循环控制和两条 FADD，不能称作纯 TMEM 服务周期。
- CTA 本地 arrive→consumer-ready 分支的乐观标定为 38 cycles，来自 44-cycle 同 SM 时间戳跨度减去已审计的 1＋5 编码间隔。跨 CTA 返回及多到达者的额外成本尚未分离；不能把这 38 cycles 当作它们的通用值。

新增单条 MMA/copy 的操作数读屏障参数 15/12 cycles 后，事件图最大循环均值从 704 修正为 767 cycles；独立逐条线性推导得到相同结果。历史两组 softmax 阶段模型的 776-cycle 界依赖即时 barrier 汇合，仍作为历史结果撤出。新的 BRA.U 实验仅验证分支后继阻塞；据此重建并删去边界分支工作量的 phase 子问题得到 770 下界，加入前向分支迁移假设后为 779。对应可行值 819/832 不是最小周期，不能当作理论界。详见 `COPY_BRANCH_EVIDENCE.md`。读屏障详见 `READ_RELEASE_AND_RETURN.md`。当前 T=1024 的周期调度仍有一个逐边和资源检查通过的可行解。**找到可行调度不等于证明最小周期为 1024**；低周期求解超时也不等于证明不可行，所以没有将这个数用于算力上限。

## 4. 条件算力上限

在上述 786 假设下：

\[
\eta_{dense}\le512/786=65.14\%,\qquad
P_{ceiling}(f)=148\times8,388,608\times f/786.
\]

| 频率/峰值口径 | 条件上限 |
|---|---:|
| 按标称 4.5 PFLOPS dense 等比例折算 | 2.931 PFLOPS |
| 按 148 SM、2032 MHz 的同频指令峰值折算 | 3.210 PFLOPS |

标称峰值和最大 boost 频率不是同一口径。主测试长序列会触及功耗限制，不能假定始终运行在 2032 MHz。9 PFLOPS sparse 也不是这里的分母。芯片规格依据见 `MODEL_NOTES.md` 所列 NVIDIA 数据表；本次服务周期另有独立 MMA 验证。

## 5. 当前实测占多少

以下为主 kernel 最优性能，实测数据只在模型构造完成后用于比较：

| H | S | 实测 PFLOPS | /标称 dense 峰值 4.5 PF | /标称口径条件上限 2.931 PF |
|---:|---:|---:|---:|---:|
|16|170100|1.7423|38.72%|59.44%|
|16|510300|1.7487|38.86%|59.65%|
|40|170100|1.7373|38.61%|59.27%|
|40|510300|1.7166|38.15%|58.56%|

最后一列是明确使用标称参考的比值，**不是严格同频利用率**。作为频率更受控的交叉检查，独立 NCU base-clock 数据中，H=16、S=170100 最优 225.951104 ms、1.0490 PFLOPS，全部有效样本的频率范围为 1079.99–1083.79 MHz。把该频率范围代入上面的理论公式，上限是 1.7059–1.7119 PFLOPS，实测占 **61.28%–61.49%**。此处未拼接不同样本的最优时长和最优 cycles，也没有用这组实测反推理论参数。

因此，现有独立证据**尚不支持“已经很接近理论极限”**。这不等于剩余差距都可优化掉：该上限省略的等待可能正是实际瓶颈。要进一步收紧，仍需识别 TMEM 竞争、跨 CTA 同步交接及共享执行资源与串行链之间的耦合；不能为了接近实测而加入未经验证的固定开销。

## 6. 同步计数的解释边界

实际调用链已核对：`PipelineUmmaAsync::consumer_wait(state, token)` 经 `PipelineAsync` 的三参数重载进入 `ClusterBarrier::wait`，使用带 hint 的 `mbarrier.try_wait`。同文件中存在 `test_wait` 的另一个重载，但原生路径没有调用它。

NCU source 导出中，correction 的 stats 首次检查失败率为 100%、O 为 30.02%、softmax QK 为 18.87%；这些是该 profiling replay 的动态诊断，不能直接代入无插桩 FA 的等待概率。NVIDIA 说明 source metrics 多数通过 SASS patching 收集，软件插桩会增加执行开销，并与硬件计时分 pass 采集。因此，同一报告中的计数和时长不保证来自同一执行时序；更不能用该失败率乘一个固定重试延迟来凑理论周期。[NVIDIA Profiling Guide](https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html#source-metrics)

固定 tile/unroll 次数可用于交叉核验静态工作量：load 展开循环 7,064,960 次正好等于 21,280 CTAs × 1,328 稳态 KV / 4。审计见 `load_wait_path_audit.json`。

## 7. 复核入口

- `ceiling_comparison.py/json`：先构造纯理论模型，再读入实测数据作比较。
- `issue_resource_bound.py/json`、`controller_bound.py/json`：逐指令计数、假设与 cycles。
- `pipeline_cycle_bound.py`：循环依赖图；`pipeline_modulo_solver.py`：条件资源调度。
- `mma_mixed_probe.cu`、`mma_mixed_try0.fit.json`、`mma_mixed_loaded_audit.json`：新增 SS/TS 混合验证。
- `PIPELINE_MODEL_PROGRESS.md`：所有已接受、拒绝或未验证参数的详细记录。
- `pipeline_cycle_forward_branch.json`、`softmax_phase_forward_branch.json`：最新分支后继依赖与前向分支迁移假设下的结果。
- `pipeline_cycle_deferred_relaxed.json`、`deferred_relaxation_check.json`：历史的 barrier 放松校验，最新模型已加入经独立验证的后继边。
- `GLOBAL_HANDOFF_AND_MEMORY.md`：本轮新增证据、无效报告、恢复状态和未验证调度假设。
- `RECOVERY_COMMIT_AND_STORE.md`、`pipeline_cycle_commit_read.json`：最新恢复状态、UTCBAR 校准及写回取时反例；GPU 故障与恢复的历史阶段需按时间区分。

所有文件保存在本地 `C:\F\Project\BenchMark\B300\FA\ldred_model_20261127`。完整最大瓶颈与紧上限仍未证明，目标继续进行。
