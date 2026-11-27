# B300 FA：scale copy、BAR/BRA.U 与前向分支补充证据

2026-11-28。本文只补充独立校准及理论模型，不改变生产 FA 和原 A/B/C 消融二进制。优先要求的 LD.RED 主对照已完成，收益为 0.54%–1.40%，见 `ABLATION_RESULTS.md`。

## 当前结论

scale copy 的独立实验没有出现数百 cycles 的额外等待。`BAR.SYNC.DEFER_BLOCKING` 后，原生 `BRA.U` 的两条路径都阻止后继 clock 提前越过最后到达者；这确认了后继指令的同步依赖，不能据此定位分支自身的 issue 时刻。另一个完全独立的前向分支实验表明，编码 stall=5 的已跳转 `BRA.U` 不能按 5 cycles 处理：短距离跳过一个 NOP 的稳定增量为 10 cycles/branch，运行时 UP0 与固定真 UPT 一致。

纳入已验证的同步位置后，控制链下界仍为 **767 cycles**。把上述前向分支成本作为明确的迁移假设，控制链变为 **772 cycles**，softmax 阶段约束求解证明的下界为 **779 cycles**。它们仍低于原有条件 issue 下界 **786 cycles**，因此整体条件上限没有变化：同频 dense FP8 peak 的 **512/786=65.14%**，按标称 4.5 PFLOPS 归一化为 **2.931 PFLOPS**。

这些是没有读取完整 FA 时延的理论约束。当前约 1.72–1.75 PFLOPS 相对上述标称归一化上限为 58.6%–59.7%；该比例使用标称频率口径，不是逐样本同频利用率。仍不能断言已经接近完整实现的紧上限，也没有证明唯一实际瓶颈。

## 1. Scale copy → MMA 消费

`copy_mma_probe.cu` 的同一二进制通过运行时参数改变 copy 目的地：不执行 copy、copy 到未使用位置、copy 到 MMA 实际消费的 SFB。每轮完成全部 MMA 和两侧 consumer 的返回后才进入下一轮，因此不会在 MMA 使用 scale 时覆盖它。K32 命令数为 1/2/4/8，分别测 SS 和 TS。每 CTA 512 线程，总 shared 179632 B，两个 CTA 合作。

每配置启动 20 次，前 10 次预热；每次 128 个闭合轮次，保留后 118 轮，共 1180 个样本。计时起点经原生指令审计移动至准备工作之后。每次启动逐项检查 32768 个 accumulator、1024 个线程计数、1024 个 copy word。模式 2 首轮先将实际 SFB 的目标 word 置零，使正确结果确实依赖被测试的 copy。

下表为完整闭合链的最小 cycles，中位数与最小值一致。不是纯 copy latency。

| 类型 | K32 数 | 无 copy | copy 到未用位置 | copy 到消费的 SFB | 消费位置相对未用位置 |
|---|---:|---:|---:|---:|---:|
| SS | 1 | 299 | 297 | 298 | +1 |
| SS | 2 | 355 | 353 | 363 | +10 |
| SS | 4 | 484 | 482 | 492 | +10 |
| SS | 8 | 740 | 738 | 747 | +9 |
| TS | 1 | 267 | 265 | 266 | +1 |
| TS | 2 | 322 | 320 | 330 | +10 |
| TS | 4 | 451 | 449 | 458 | +9 |
| TS | 8 | 707 | 705 | 714 | +9 |

无 copy 比未用位置 copy 慢 2 cycles，说明不能将前两列直接相减命名为纯 copy 发射成本。主要对照是后两列：同一条实际执行的 copy 只改变目的位置。native 稳态 K/V copy 到相应首条 MMA 的编码间隔分别至少为 62/148 cycles，已经大于本实验可见的额外等待；这是“较可能被隐藏”的证据，不能外推为所有竞争状态下的保证。

NCU 验证 12 个实际加载内核：MMA 每条执行 128 次；copy 的 predicated-on thread 次数在关闭模式为 0、另外两种为 128，移动后的起点和首条 MMA 与目标二进制一致。NCU 时延不参与上述数据。

**失败保留：** try0 初始化误写 `0x007f7f7f`，使第四个 scale byte 错误，SS 四命令 golden 失败。try0 全部时延作废；修成 `0x7f7f7f7f` 后重编译并审计，try1 全部通过。旧源文件、二进制、日志封存在 `copy_mma_rejected_init.tar.gz`，没有挑选保留其看似正常的子配置。

## 2. Named barrier 的真正阻塞位置

上一轮独立 clock 紧随 BAR 时可以提前执行，所以“BAR issue 后一切指令立即等待”的假设已经撤销。native FA 在 BAR 后紧接 `BRA.U !UP6`，本轮专门检验这类指令。

`named_uniform_probe.cu` 保留 live IMAD 校验链和跨 warp shared 数据读取。leader 在 barrier 前额外等待 512/2048/8192 cycles，其余 warp 先到。测试 1/4/8 warp，以及 leader 在首/末 warp。三个模块共享同一指令布局：普通 P 分支对照、`BRA.U !UPT` 未跳转、`BRA.U UPT` 已跳转；后两者只替换该分支，保留目标、stall、yield。clock 边界调整对三者相同。

60 配置全部数据检查通过，每配置保留 1180 样本；全部轮次中后继 clock 早于 leader 到达的计数均为 0。普通 P 和 uniform 分支的同结果路径一致。1/4 warp 的 leader start→后继 clock 为未跳转 32、已跳转 37 cycles；8 warp 为 34/43。这些包含 BAR、分支和调度的组合成本，不能直接作为 named barrier 的纯尾延迟。

四次 NCU 加载核验逐条确认 WARPSYNC、起点、BAR、branch、两条路径 clock 的顺序和目标。8 warp ×128 轮，BAR 和 branch 各执行 1024 次；选中路径 clock 1024 次，另一条为 0。Driver 查询实际 static shared=64、dynamic=179568、registers=20，总 shared 与 FA 一致。

模型只增加四条 **BAR(k)→分支后继(k)** 的零延迟边：G0 目标 `0x9c40`，G1 目标 `0x9ce0`。没有恢复 BAR→branch 的更强假设。为了构造安全的 phase 下界，phase 子问题进一步省略边界分支的工作量，按本轮 BAR 最后 issue 到下一轮 BAR 最后 issue 计跨度。555 个节点、572 条边，45 秒求解得到下界 770、可行解 819；819 不是已证明的最小周期。

## 3. 原生前向 BRA.U 的独立成本

`uniform_branch_probe.cu` 编译出 live IMAD 骨架后，在独立 cubin 中构造经过逐字节审核的 branch/NOP 序列。生产 FA 未修改。每个 body 有 15/31/63 个 branch pair；原循环控制、模块大小、运行时 offset 元数据不变。全部 IMAD 骨架替换后预期输出是每个线程的初值，512 个输出每次都检查。

每条测试 branch 的编码 stall=5、NOP stall=1。四种模块：

- fallthrough：`BRA.U !UPT`，不跳转并执行 NOP。
- taken_next：`BRA.U UPT` 跳到紧邻 NOP，NOP 仍执行。
- taken_skip：`BRA.U UPT` 跳过 NOP。
- taken_dynamic：同样跳过 NOP，使用循环控制已准备好的运行时 UP0；最后一轮 UP0 为假，落入 NOP。

64 和 1024 轮拟合，256 轮不参与拟合。1 warp 和每个 SMSP 一个 warp 的结果完全一致，留出误差全为 0。下表为 cycles/完整循环：

| 分支对数量 | fallthrough | taken_next | taken_skip | taken_dynamic |
|---:|---:|---:|---:|---:|
| 15 | 108 | 189 | 168 | 168 |
| 31 | 204 | 373 | 328 | 328 |
| 63 | 396 | 741 | 648 | 648 |

fallthrough = 6×pairs+18；taken_skip 与 taken_dynamic = 10×pairs+18。take-next 的 branch+NOP 增量为 11.5 cycles/pair，有布局相关差异，因此没有把它压成统一“额外 5 cycles”公式。动态分支最后一轮路径不同，影响截距，不影响上述稳定斜率。四个同 SMSP warp 的争用数据及非零留出误差全部保留，未拿来拟合纯单 warp latency。

108 配置各预热 10 次、测量 10 次，全部 golden 通过。NCU 核对 12 个实际内核的每个测试 branch/NOP 及绝对跳转目标：每条 branch 执行 64 次；NOP 在 fallthrough/taken_next 为 64、taken_skip 为 0、taken_dynamic 为 1。排除了驱动使用另一份代码或编译器删除测试指令。

将 10 cycles 外推至 native 的其他前向距离，是明确保留的迁移假设；没有给 backward branch 或 P branch 增加延迟。模型恰好改变六条 forward BRA.U 的出边，控制链由 767 增加到 772。phase 下界变为 779、可行解 832；832 仍不能用作理论最小周期。旧 776 phase 数字仍是历史假设下的结果，不因这次实验自动恢复。

## 证据、复算与限制

关键数据：`copy_mma_try1.results.json`、`copy_mma_loaded_audit.json`、`named_uniform_loaded_audit.json`、`uniform_branch_loaded_audit.json`、`named_branch_model_check.json`、`pipeline_cycle_forward_branch.json`、`softmax_phase_forward_branch.json`。原始 NCU CSV/report、实际加载模块、构建命令和 telemetry 均在本地 raw snapshot 中按 SHA256 核验。源码仓库只提交便于审核的源代码、SASS、日志和摘要；大体积原始文件保留于本地备份。

所有 GPU 测量使用空闲检查和进程监控，没有停止无关任务；所有 profile 时间只用来检查执行内容。还未分离的 store/wait、单向 cluster handoff、真实发射策略与资源争用仍不能用完整 FA 实测时间拟合。下一步应检验这些耦合约束，而不是把 512、772、779、786 直接相加，也不能把可行调度当理论上限。
