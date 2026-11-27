# TMEM 写回、发布与消费者等待：独立校准

更新：2026-11-28。生产 FA、原来的 LD.RED 消融数据和已接受理论参数均未修改。

本轮确认了一个可复核的**局部组合测量**：单个 producer warp 0 的 `STTM.x16 → wait::st → mbarrier arrival → consumer warp 12 的成功等待分支`，在同一 SM 上扣除已审计的取时与退出编码间隔后为 **75 cycles**。它不是纯 STTM 或纯 fence 延迟，也不能直接推广为原生 16 个生产 warp、两个 CTA 的完整发布成本。

当前理论结果仍为：Tensor Core 服务 512 cycles、控制循环条件界 772、最忙 scheduler 发射条件界 786。把这个局部组合成本作为额外假设加入依赖图，控制循环界仍为 772；不能据此补齐与整段 FA 实测之间的差距。

## 探针边界

- 两个 CTA 的 cluster，每个 CTA 512 threads，总 shared memory 179632 B，分配 512 列 TMEM。rank 1 只参与分配和轮间同步，没有参与被测发布。
- rank 0 的 1、4、8 个 producer warp 各写 16 个 word/thread，数据随轮次和线程改变；发布屏障的 arrival count 为 producer 数乘 32。
- consumer warp 12 先发 ready 信号，再执行原生 CUTLASS wait。producer 额外延迟 128、512、2048 cycles，让等待先发出。起止时钟都属于 rank 0，并核对 SM ID。
- 取时结束后，warp 8–11 按各自合法的 TMEM 行读取每一个元素。每轮检查完再允许覆盖。每次 kernel 后还核对 1024 个线程的 arrival 和 mismatch 计数。
- 每配置 10 次预热、10 次正式 launch；每次 128 轮，正式 launch 去掉前 10 轮，共 1180 个样本。CPU 循环、启动及同步不进入时钟差。

TMEM 的 warp 内行访问限制依据 [NVIDIA PTX ISA 13.0，§9.7.16.8.1](https://docs.nvidia.com/cuda/archive/13.0.0/parallel-thread-execution/index.html)：warp 在 warpgroup 内的序号决定可访问的 32 行；检查代码同样必须遵守这个限制。

## 只改取时控制位的实验

编译器把初始 clock 排在数据准备之前。二进制调整将它移到 STTM 紧前，并把原位置消失的 7-cycle 间隔保留在上一条指令上，防止破坏前面的谓词或数据依赖。其他指令顺序保留，跳转目标、受保护元数据和无 PTX 回退均检查。

随后只改起始 CS2R 的 stall field，每个变体相对基准只改变一个字节。原位置保留的间隔不变。

| 起始 clock 的编码间隔 | 单 producer 最小值 / 中位数 | 减去起始间隔 |
|---:|---:|---:|
| 3 | 88 / 88 cycles | 85 |
| 7 | 92 / 92 cycles | 85 |
| 11 | 96 / 96 cycles | 85 |

三个 producer 延迟均得到同样的最小值和中位数。原生路径标记版本在 delay=128、gap=3/11 时有少量高 1 cycle 的样本，原始数据及各值计数全部保留；并非声称每一个样本都相同。

基准 consumer 的成功路径为：

```text
1060  SYNCS.PHASECHK.TRANS64.TRYWAIT
1070  @!P1 BRA fallback       // stall 5
1080  BSYNC B2               // stall 5
1090  CS2R end_clock
```

用原有的 consumer arrival 计数器 R31 记录**原生第一次失败分支**：仅将失败分支重定向到原本未使用的 padding，增加计数后返回原 fallback。成功路径不执行新增指令。所有 27 个标记配置的 consumer 计数均为 0，数据校验通过，因此这些配置走的是上述成功路径。与未标记版本的单 producer 最小值完全相同。

扣除成功分支到 end clock 的 5+5 编码间隔，得到 `85−10=75`。这是带明确边界假设的组合校准，不是 ISA 保证的通用延迟；尤其没有单独消除可能存在的资源竞争成本。

基准 gap=7 下，多 producer 的观测如下：

| producer warp 数 | 三种 delay 的最小跨度范围 | 中位数范围 |
|---:|---:|---:|
| 1 | 92 | 92 |
| 4 | 91 | 92–93 |
| 8 | 87–90 | 92–93 |

表中是未标记基准原始 clock span，以最后一个 producer 的起始时刻为起点。多个 warp 的起始偏斜、scheduler 分组和到达竞争会改变结果，不能把单 warp 的 75 cycles 当作所有 producer 的共同参数，也不能从多 warp 数值倒推出纯 store 延迟。

## 排除的结果

1. 最早的 `tmem_publish_try0` 非法访问，全部无效，已完整封存。审计发现两个独立问题：校验 warp 12 跨行读取，以及移动 clock 后未保留旧间隔。两处均修正；没有用这次同时修复来宣称某一个问题是唯一运行时根因。
2. 直接在 PTX wait 循环加重试计数改变了编译后的等待路径，单 producer 变为 129 cycles。它只计 PTX 超时重试，并不计第一次原生 PHASECHK 失败，故不用于校准。
3. 用空 inline asm 保留一个源代码标记的版本被编译器完全优化掉；其完整指令序列与基准相同。它没有提供动态路径证据。最终采用的是上面逐指令审计的原生失败分支标记。
4. 先前 clock-only store 探针的 19-cycle 候选仍然无效；本次实验没有恢复这个参数。

## 理论模型中的意义

`tmem_publication_sensitivity.py` 只读取 SASS 模型和独立参数，不读取整段 FA 的性能。它在原有图上添加两条假设边 `g0/g1:abe0 → mma:2fb0`，iteration distance=1，即本轮 P 写回约束下一轮控制循环使用 P。

| 假设组合成本 cycles | 最大循环均值 cycles |
|---:|---:|
| 0、38、66、75、85、100、128、192、256 | 772 |
| 384 | 827 |

这个扫描是敏感性分析，**不是新增已验证参数**。它说明在当前乐观依赖图内，局部发布链的这个量级没有超过已有控制循环。跨 CTA 完整发布、其他执行资源竞争以及调度策略仍未被这个实验覆盖；不能把“模型没有变大”解释成实际 FA 不受同步影响。

因此整体条件界仍为 786 cycles，对应同频 dense FP8 峰值的 65.14%。此前标称口径上限 2.931 PFLOPS、长 shape 实测约占该参考上限 58.6%–59.7% 的结论没有变化，仍未证明接近完整理论极限。

## 复核与归档

- `tmem_publish_handoff.cu`、`prepare_tmem_publish.py`、`run_tmem_publish.py`：主体探针和 clock 边界调整。
- `prepare_tmem_publish_gaps.py`、`run_tmem_publish_gaps.py`：逐字节相同条件下的 3/7/11 间隔控制。
- `prepare_tmem_publish_native_path.py`、`run_tmem_publish_native_path.py`：原生首次失败分支标记。
- `audit_tmem_publication.py`、`tmem_publication_runtime_audit.json`：54 个有效配置的结果、runtime executable 哈希、无 PTX 回退、完整数据检查和路径计数。
- `tmem_publication_sensitivity.py/json`：不改变正式模型的敏感性扫描。
- `publication_followup_raw.tar.gz` 及 manifest：76 个原始文件，含失败尝试、原始二进制、SASS、日志、telemetry 和逐样本数据。下载到本地后逐文件 SHA256 复核通过。

本轮没有运行 NCU SourceCounters，没有修改原生 FA，没有终止其他用户的 GPU 任务。结束时 GPU 空闲。完整最大瓶颈与紧上限仍待建立。
