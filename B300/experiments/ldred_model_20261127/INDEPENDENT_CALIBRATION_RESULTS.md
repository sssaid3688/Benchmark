# 独立硬件参数与流水模型进展

更新：2026-11-28。正式 LD.RED 消融已完成，见 `ABLATION_RESULTS.md`。本文件记录理论模型的输入和适用边界；完整流水的最大瓶颈仍在分析，不能把这些局部参数当成最终 FA 周期。

## 已验证的 MMA 参数

工作单位为两个 SM 合作完成 M256、N128、K128。QK 用 SS，PV 用 TS，均为 MXFP8，四条 K32 MMA 构成一个 K128 tile。

| batch 中的 K128 tile 数 | QK SS：每 tile cycles | PV TS：每 tile cycles |
|---:|---:|---:|
| 1 | 672 | 641 |
| 4 | 360 | 352.25 |
| 16 | 282 | 280.0625 |
| 64 | 262.5 | 262.015625 |

先用 8/32/128 次外层迭代的斜率消除一次性开销，再对 batch=4/16/64 的斜率拟合：

```
QK: cycles_per_batch = 256 * batch + 416
PV: cycles_per_batch = 256 * batch + 385
```

拟合数据均呈线性；N256 对照得到 512 cycles/tile。由工作量除以峰值吞吐得到的 QK=256、PV=256，与独立实验的服务速率一致。因此不能以“MXFP8 MMA 只跑到硬件一半吞吐”解释当前 FA。

672/641 包含指令发射、commit、等待完成和循环控制，**不是纯 MMA 延迟**，也不能直接相加成 FA 稳态周期。QK(k+1) 与 PV(k) 的发射和两个 S/P 缓冲允许重叠。

实验以运行时 batch/iterations 控制工作量，所有 MMA 都累计到最终 C，并逐元素检查 `iterations*batch*128`；反汇编验证每个计时循环保留四条目标 MMA。源文件为 `mma_microbench.cu`，六个内核的审计为 `mma_sass_audit.json`，有效原始数据为 `mma_microbench_try3.*`。try0/1 有外部 GPU 干扰，try2 为已修复的旧版本挂起，不纳入结果。

## Barrier 交接参数

独立实验让 producer 先等待 consumer 就位，然后延迟、arrive；consumer 在 wait 返回后读取同 SM 的 clock。每个配置取 738 个有效样本，检查时间戳顺序。

| consumer warp 数 | producer 延迟 128/512/2048 cycles：交接跨度 | 延迟 8192 cycles：交接跨度 |
|---:|---:|---:|
| 1 | 88 | 149 |
| 4 | 94 | 155 |
| 8 | 102 | 165 |

每格的最小值、中位数和 P90 相同。跨度从 producer arrive 前的 clock 到最后一个 consumer 返回后的 clock，含计时指令和消费者退出路径，不是单条 mbarrier 的纯硬件延迟。长等待进入不同等待状态，不能统一使用一个常数。

另一个 ready-barrier 依赖实验得到 72.28125 cycles/迭代；对照 SASS 扣除明确的 SELP/分支/循环成本后，得到 **61 cycles 的 ready-check 结果延迟推断值**。这是独立微基准参数，不能用完整 FA 的运行时延反推。

## 操作数反馈与 scale-factor copy 对照

`mma_read_feedback.cu` 将运行时零掩码异或到描述符，保证依赖不被常量折叠；对照臂把异或接到独立、写回的反馈值。每条 MMA 的 K=32，逐元素检查累计结果，四个编译内核均保留一条循环内 MMA。

审计发现：两臂都因其他 TMEM 地址寄存器刷新而含 MMA 操作数读屏障，且指令调度存在差异。因此**不能把两臂差值称为纯 idesc 读依赖开销**。batch=4/16/64 拟合出的稳态服务斜率均为 64 cycles/K32，未发现因此低于峰值吞吐的证据。

`utccp_microbench.cu` 单独测试与 FA 一致的 `UTCCP.T.S.2CTA.4x32dp128bit`，初始化和复制完成后的 TMEM 数据逐元素检查。反汇编确认目标 copy 保留；拟合结果：

```
固定描述符控制：28 * batch + 352 cycles
描述符反馈版本：29 * batch + 348 cycles
```

这里包含地址刷新、反馈和循环控制。它们不等于纯 copy 延迟；batch=1 的 380/377 cycles 也包括提交及等待。源码级差值不满足严格的单指令因果对照，记录编译差异，不能拿差值套用到 FA。

## 可复现的第一层串行约束

`controller_bound.py` 只读取当前 A 臂 ResidualMask 内核 SASS，不读取 FA 性能结果。选取 MMA steady loop 0x2820–0x3520，排除首次 PV 才执行的常量 P-SF copy：

- 206 条发射指令，编码 issue 间隔合计 470 cycles。
- 四次 ready-check 的独立参数为 61 cycles；考虑它们与已发射指令重叠后，额外等待为 59+57+59+59=234 cycles。
- 所有其他可变延迟、read barrier、UTCCP 完成、生产者未就绪、warp 竞争都乐观地记为零。

在 SASS stall 控制码解释、ready-check 参数可迁移、谓词关闭指令仍保留编码发射间隔这些假设下：

```
T_controller >= 470 + 234 = 704 cycles / cooperative iteration
T_tensor_resource = 512 cycles
P_bound / P_dense_same_clock <= 512 / 704 = 72.73%
```

按 148 SM、2032MHz 对应 3.583 PFLOPS 的乐观上限；将同一比例应用到标称 dense 4.5 PFLOPS，对应 3.273 PFLOPS。后者只是标称频率口径的归一化结果。两种口径不能混用，长任务的实际频率还受功耗限制。

**704 是理论约束计算，不是实测 FA cycles；但仍是条件成立时的宽松下界，不是完整流水周期。** 它说明只计算 TC 的 512 cycles 已过于乐观，尚不能证明 1.7 PFLOPS 接近完整实现的理论上限。不要把未验证的 `dependency_model.py` 贪心调度结果替换为最终结论。

## NCU 用于验证瓶颈方向，不用于生成理论 cycles

H16/S170100、A 臂，在基础频率下单独采集诊断：SM compute SOL 52.63%、SM memory SOL 48.90%，XU 活跃 33.10%、FMA 活跃 34.87%、ALU 活跃 29.50%，DRAM 吞吐约 0.12%。没有看到这些整段平均指标接近饱和。

PC sampling 中 long-scoreboard 的主要位置是 correction 等待 softmax stats、softmax 等待 QK 完成，以及一次性的 epilogue 等待。必须对应实际 PC；不能因为 NCU 通用提示写着 L1TEX 就认定是 HBM 或寄存器 spill 瓶颈。short-scoreboard 主要集中在 score TMEM load 的结果使用和 P 发布。PV 描述符刷新确实有读屏障，但其采样量较小；不同 warp 角色数量不同，也不能简单把各角色样本数排名当作关键路径排名。

这支持继续分析 **QK → S load/barrier → softmax/P → PV → O correction** 的循环交接约束，尚不足以唯一确定完整流水的最大瓶颈。

## 明确未通过的模型验证

单次 TMEM load 的假设参数不能准确预测两次 load 组合；进一步加入 issue 间隔后，8-warp 留出验证仍不匹配。`tmem_parameter_inference.json` 保留失败结果。不能采用这些参数来调出接近实测的 FA 理论周期。

待完成：以独立参数和真实缓冲生命周期构造完整循环依赖图，明确哪个回路决定周期，并与硬件资源下界取最大值。当前数值只用于约束模型，不宣称已完成全流水建模。

## 补充：commit 频率不能解释主要吞吐差距

`mma_commit_frequency.cu` 保持四条 K32 MMA 构成一个 K128 tile，分别测试每 batch 一次 commit、每 tile 一次和每 tile 三次 commit。barrier 的到达计数在计时区间外设置；每个输出都验证为 `iterations * batch * 128`。SASS 审计确认六个内核均保留四条循环内 MMA，数据为 `mma_commit_frequency_try0.*`。

| 操作 | commit 方式 | batch=1 cycles/tile | batch=64 cycles/tile | batch=4/16/64 拟合服务斜率 |
|---|---|---:|---:|---:|
| QK SS | 每 batch 一次 | 672 | 262.500000 | 256 |
| QK SS | 每 tile 一次 | 685 | 262.703125 | 256 |
| QK SS | 每 tile 三次 | 689 | 262.765625 | 256 |
| PV TS | 每 batch 一次 | 641 | 262.015625 | 256 |
| PV TS | 每 tile 一次 | 658 | 262.281250 | 256 |
| PV TS | 每 tile 三次 | 661 | 262.328125 | 256 |

这个独立微基准没有显示 commit 频率导致 TC 稳态服务吞吐下降。它不能排除完整 FA 中 consumer 唤醒、操作数就绪和 producer 控制流造成的等待，也不是把完整 FA 的 commit 删除后得到的消融。

## 补充：指令发射资源的约束

`issue_resource_bound.py` 从同一 native A 臂 ResidualMask SASS 计算动态稳态路径长度，不读取 FA 时延或 TFLOPS。每个 warp、每个 tile 的最短路径分别为 G0=284、G1=273、correction 不 rescale=23、MMA controller=206 条。leader SM 的最低发射工作量因此为：

```
4 * (284 + 273 + 23) + 206 = 2526 warp instructions
T_issue >= 2526 / 4 = 631.5 cycles
```

NCU 设备属性给出每 SM 最大 IPC=4、每 scheduler 最大 IPC=1。以上忽略 load warp、额外轮询、O rescale 等工作；还依赖所列谓词指令均消耗发射槽这一假设。

如果 warp 采用固定 `warp_index % 4` 分配到 scheduler，则 warp 0/4/8/12 同时承载 G0、G1、correction 和 MMA，最忙 scheduler 的工作量为 **786 条，至少 786 cycles**，对应同频 dense peak 的 65.14%。但本机精确映射尚未独立验证，**786 是额外假设下的条件下界，不是已确定的 FA 周期**。不采用该映射假设时，只保留 631.5 的总资源约束。先前只模拟两个 softmax warp 的 scheduler 会漏掉其他角色的发射竞争。

## 补充实验（现已完成，详细数据另见流水模型进展）

- `mma_ready_handoff.cu`：producer 发出 1/2/4/8 条 K32 MMA，1/4/8 个 consumer warp 等待完成；只比较同一 SM 的时间戳，并逐元素检查输出。编译后的计时起点到第一条 MMA 之间仍有操作数准备指令，结果必须解释为组合跨度，不能直接称为纯 MMA latency。
- `tmem_store_probe.cu`：独立测试 x2/x16/x64 store、wait、源寄存器覆盖的依赖链，审计保留目标 store 和等待。`fence_view_async_tmem_store` 实际包含 `tcgen05.wait::st.sync.aligned`，不能简单记为零成本。结果仍含循环和寄存器覆盖成本。
- `b300_fa_role_delay`：同一二进制使用运行时参数，分别在 MMA、softmax、correction 的入口插入已审计的 clock 延迟；先检查精度与零延迟基线，再做同频敏感性实验。注入代码改变了整数指令调度和寄存器分配，不能忽略它与 native 的差异。native 中减少的 HFMA2 均为常量构造，核心 score 浮点运算及 TC/TMEM opcode 数保持不变。角色敏感性只验证依赖图，不作为理论 cycles 的拟合输入。

上述三个实验已完成：MMA ready 24 配置、store 9 组斜率、角色扰动 5 个 golden 与 28 次性能运行。角色扰动为 clock 轮询，会增加 issue 压力，不能解释成纯延迟注入。组合参数、原始数据和模型适用边界见 `PIPELINE_MODEL_PROGRESS.md`。没有终止其他用户的进程。
