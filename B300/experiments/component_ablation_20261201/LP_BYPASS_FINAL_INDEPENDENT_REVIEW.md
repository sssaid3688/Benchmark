# 最终 constant-P 组合消融：独立复核

20 批结果独立 CPU 核验通过：4 个 smoke、4 个实际加载 identity、8 个 NSYS 性能批次、4 个普通 counter。所有实际所选 host 对象均提取出正确完整 cubin；8 份 NCU 报告的完整函数机器字、全部 SASS 和原始 CSV 数值/单位匹配；8 份 NSYS 的两个主核时间从 SQLite 重算一致。全部原始 telemetry 分类重算一致，原标签与 eligibility 未修改。没有运行 GPU，也没有重复归档。

## 两个固定 O 策略下都存在收益

两个 shape 均为 B1、H40、D128。每批预热10次、正式2次，下表只取该批两个 NSYS 主核时长的较小值。

| S | O 策略 | oneadd 保留 score load / ms | constant-P / ms | 时延减少 |
|---:|---|---:|---:|---:|
| 170100 | 全跳过 | 232.929020 | 210.665871 | 9.558% |
| 170100 | 全执行 | 256.408364 | 216.400727 | 15.603% |
| 510300 | 全跳过 | 2387.012096 | 2138.782336 | 10.399% |
| 510300 | 全执行 | 2639.425542 | 2322.397894 | 12.011% |

因此，这组收益不能全部解释为 O correction 跳过率提高；同一固定策略下也有收益。两种策略的差额仍包含流水重叠及运行状态变化，不能简单当作可加减的独立 O correction 成本。

## 动态工作量和周期

固定 O 全跳过的普通计数器中，两个 shape 的实际 FP8 ops、tensor 指令数、raw STT 均完全相同。实际 ops 分别为593,098,073,702,400和5,335,207,032,913,920；tensor 指令数分别为565,622,400和5,088,049,920，符合 `ops=16777216×C×N`、`instructions=16×C×N`。

| S | arm | elapsed cycles / step | TC active cycles / step 估计 | TMEM active cycles / step 估计 | cycles/time MHz |
|---:|---|---:|---:|---:|---:|
| 170100 | keep load | 1699.464 | 1023.927 | 1216.816 | 1712.261 |
| 170100 | constant-P | 1546.767 | 1023.959 | 1116.920 | 1745.995 |
| 510300 | keep load | 1695.115 | 1024.019 | 1216.754 | 1496.405 |
| 510300 | constant-P | 1540.551 | 1024.005 | 1116.746 | 1510.873 |

`C=40×ceil(S/256)`、`N=ceil(S/128)`；elapsed 为148个 SM 的平均 cycles 合计再除以逻辑双 Q-KV step 数 `C×N`。TC/TMEM 估计再乘报告的活动百分比；百分比只有两位小数，对每项 active cycles 约产生±0.08 cycle 的显示舍入范围，不能将末位小差异解释为真实工作变化。

总 cycles 减少8.985%和9.118%；同次 NCU cycles/time 推导频率分别增加1.970%和0.967%。NCU 时间减少10.744%和9.988%，因此时间收益含频率伴随变化。该频率来自本次 NCU 捕获，不能直接套到另一次 NSYS 最优样本。

| S | keep raw LDT | constant-P raw LDT | raw LDT 减少 | 两边相同的 raw STT |
|---:|---:|---:|---:|---:|
| 170100 | 18,396,134,400 | 309,836,800 | 98.316% | 4,807,577,600 |
| 510300 | 165,401,821,440 | 2,625,061,120 | 98.413% | 43,247,786,240 |

两个 LDT 差额分别为18,086,297,600和162,776,760,320，精确符合 `512×C×(N−1)`；首 KV score 读取保留。逻辑删除的 bulk score payload 是 `131072×C×(N−1)` bytes，因此这组差分对应256的经验比值。只验证此 bulk x32 差分，不能推广成所有 raw metric 的物理字节换算，更不能套到 scalar x1 stats。

**raw LDT 减少约98%，TMEM 归一 active cycles 只减少约8.21%。** TMEM 活动百分比反而从71.60%→72.21%、71.78%→72.49%，因为总时长也缩短。TMEM active 含混合活动与重叠，不能解释成纯 LDTM 服务时间；也不能用 TC/TMEM 两个活动数值的比值推出硬件性能上限。

## 这组消融能够与不能够说明的内容

实际稳态从235条指令变为63条：score `LDTM.x32` 4→0、标量 ADD 128→0、FP8 pack 64→1；4 个 P stores 以及必要同步仍保留。重新编译同时改变值、依赖和排程，P 从真实 score+1 变成常量。它是一组更广的 constant-P 诊断，无法把9–16%的收益单独归因于 score load。

动态 QK/PV 工作量没有被编译器删掉；TC active 归一值仍约1024。这使“收益来自把 MMA 一起删了”的解释不成立，但仍不能据此证明某个单一剩余瓶颈。两臂都改变了 FA 数学，不是正确 FA 的吞吐量结果。

全部新批次保留原始 `NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_PROFILED_PROCESS`、`CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES`，eligibility 均为true；它们只表示整个进程窗口的离散观测，不证明逐 kernel 恒频或独占。

逐批核验及完整数值：`lp_bypass_twenty_independent_review_v1/review.json`。实际 fixed-skip 函数 SHA 分别为 `3d53bbbff2373e4d169d20e0ff2cf116ef2ac390bf1342e1d5d64ee18a3f2193` 和 `0c14637d1627e6b449323cfb06119a4821819ed6fada83337f15b0485c2fd753`。原始20批完整小证据由主归档流程统一保存。
