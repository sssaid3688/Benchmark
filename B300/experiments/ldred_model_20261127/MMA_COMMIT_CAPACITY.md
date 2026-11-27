# Tensor Core 完成通知的吞吐与短流等待反例

更新：2026-11-28。这里的 cycles 来自独立硬件实验，没有从完整 FA 时延反推参数。生产 FA 和正式 LD.RED 消融未修改。

本轮确认：固定、互不重叠的 SS/TS 累加器上，持续发出每对 4 条 QK MMA、4 条 PV MMA，即使每对附带 4 次 UTCBAR 完成通知，长指令流增量仍为 **512 cycles/对**。这加强了已有 TC 服务参数，但没有收紧整体 786-cycle 条件界。

短流的额外跨度不能直接迁移为硬件尾延迟。等待路径对时序敏感，本轮所有截距均未加入理论模型。

## 控制变量

原生 FA 每轮有 QK 完成、PV 完成及两次 KV 归还，共 4 个 UTCBAR；此前混合吞吐实验在很多 MMA 之后才通知一次。

[NVIDIA PTX ISA 13.0 §9.7.16.12.1](https://docs.nvidia.com/cuda/archive/13.0.0/parallel-thread-execution/index.html) 定义 commit 异步跟踪此前操作，完成后向指定 mbarrier 发出一次 arrival；multicast mask 选择接收 CTA。规范没有给出固定延迟或吞吐。

本探针使用 2-CTA cluster、每 CTA 512 threads、179632 B shared memory、512 列 TMEM。leader warp 12 的一个 elected lane 发出 MMA、通知并执行被测最终等待。两累加器地址互不重叠，输入和 scale 固定。

每次 launch 检查两个 CTA 的全部 65536 个输出，预期每元素为 128×pair_count；同时检查 4 个通知屏障在两个 CTA 上的 16 个 phase 状态。

| flags | 每对启用的中间通知 |
|---:|---|
| 0 | 无 |
| 1 | QK 后 1 次 |
| 2 | PV 后 1 次 |
| 3 | QK、PV 各 1 次 |
| 4 | 两次 KV 归还 |
| 7 | 全部 4 次 |

分别测试只通知 leader（mask=1）和通知两个 CTA（mask=3），正反两轮，每项 10 次预热后记录 10 个 GPU clock 差。CPU 循环、启动和读回检查不在时间戳内。

编译器最初把部分 mask 读取也放在通知谓词下。公共测试二进制将 8 条 LDCU/ULOP3 准备工作统一改为无条件执行，4 条 UTCBAR 保留运行时谓词。审计确认只改变 8 个字节，其他指令、控制字和顺序不变。所有 flags 使用这个同一公共二进制。

## 长流容量

用 pair_count=128、512 计算增量，用未参与计算的 64、256 验证。2 个方向×6 个 flags×2 个 mask，共 24 组直线，全部斜率为 512，全部留出点最小值误差为 0 cycles。96 个配置输出和通知状态全部正确。

| flags | 斜率 cycles/对 | 原始时间戳跨度的截距 cycles |
|---:|---:|---:|
| 0 | 512 | 416 |
| 1 | 512 | 1028 |
| 2 | 512 | 413 |
| 3 | 512 | 1066 |
| 4 | 512 | 414 |
| 7 | 512 | 1142 |

两个 mask、正反方向相同。斜率支持持续流容量；截距还包含首个 MMA 之前的准备、最终等待和控制路径，不能称为纯 commit 或 TC 延迟。

## 短流反例

另一个 host 程序只改变长度为 1、2、4、8、16、32。完整 device 指令与长流程序逐项相同。144 个配置全部正确。

例如 sweep=0、mask=3：

| pair_count | flags=0 原始跨度 | flags=7 原始跨度 |
|---:|---:|---:|
| 1 | 1537 | 1693 |
| 2 | 1440 | 1495 |
| 4 | 2464 | 3190 |
| 8 | 4512 | 5238 |
| 16 | 8608 | 9334 |
| 32 | 16800 | 17526 |

算 1 对反而比 2 对慢，否定了“工作量×512＋固定硬件尾部”的通用解释。尤其不能把 1142−416=726 当作 FA 每轮额外开销。

## 原生分支标记

最终等待首次检查在 PC 4770，首次失败分支在 4780。只将该失败分支重定向到未使用的 padding，对保存的 start timestamp 加入高位标记后返回原 fallback；host 从 elapsed bit63 解出是否进入失败分支。成功路径不执行新增指令。

144 个标记配置的 10 次预热及 10 个正式样本全部进入首次失败分支，MMA 输出及 phase 检查全部通过。增加标记后，一些短流最小值反而降低 66 cycles；长一些的配置不变。

标记发生在首次分支决定之后，可用于确认这个决定；它改变了之后的时序，标记版本时长不用于理论校准。这不证明首次失败次数解释了全部差值——这些配置首次都失败。它说明还需拆解等待路径，不能猜一个固定尾部。

最初跳转编码遗漏反向位移的高位符号扩展，反汇编断言在任何 GPU 运行前拦截了错误目标。失败构件已保存；修正后核对精确跳转目标再运行，没有执行错误构件。

## 迁移边界

1. 中间屏障在一个 phase 内累计 pair_count 次 arrival，没有模拟原生逐 tile 的 phase 重用、消费者反馈或可能的通知合并行为。因此只能讨论这种持续流容量。
2. 被测最终 wait 只有一个 elected lane；原生 FA controller 的 pipeline wait 通常由整 warp 参与。短流等待结果不能直接迁移。
3. 没有 softmax、TMA loader 或原生 S/P 双缓冲，没有验证完整联合调度的最优周期。
4. 没有使用 NCU SourceCounters。检查的是运行文件哈希与无 PTX 回退，不声称取得 device-memory SASS 或动态计数。

下一步优先用同一二进制切换 1 lane / 整 warp 等待，再考察逐 tile phase 重用。正式模型保留 TC 512、控制循环 772 和整体发射条件界 786，没有加入这里不稳定的截距。

## 复核文件

mma_commit_stream.cu、mma_commit_window.cu、mma_commit_marker.cu 的原始 device 指令完全相同，prepare/run 脚本保存对照过程。audit_mma_commit_capacity.py 及对应 JSON 复核 384 个有效配置、24 个斜率和 144 个分支标记配置。

原始二进制、静态失败构件、SASS、逐样本数据和 telemetry 保存在 commit_capacity_raw.tar.gz 及 manifest。
