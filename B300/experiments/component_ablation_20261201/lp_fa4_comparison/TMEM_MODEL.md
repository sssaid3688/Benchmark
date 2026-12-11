# LP-FA4 TMEM 与自然 correction：独立模型复核

**2026-12-02 更正：本文件保留的是已被fixed-skip/fixed-execute计数器推翻的旧假设。下文4.550457%/2.278541%不得继续作为结论。错误来自把scalar stats也按bulk统一因子换算；当前以 `TMEM_FIXED_COUNTERS.md` 与 `TMEM_FIXED_COUNTER_AUDIT.json` 的实测差分3.769207%/1.497291%为准。源码logical stats字节未被推翻，不能改称真实搬运翻倍。**

状态：只用既有两shape NCU 原始计数做 CPU 精确算术复核；未新跑GPU。下表是**逻辑流量模型的反推量**，不是硬件直接记录的 correction 事件数。尚未用 fixed-skip/fixed-execute 的普通计数器验证归一化和分解。

H40、B1、D128、双Q：`C=40*ceil(S/256)` 为总logical work tile数，`N=ceil(S/128)`，`W=C*N`。实际物理grid148不应替代C。

## 从源码建立逻辑字节

| 数据 | 独立逻辑字节模型 | 原因 |
|---|---:|---|
| score读 | 131072 W | 每步双Q，2×128×128个FP32分数 |
| P写 | 32768 W | 每步双Q，2×128×128个MXFP8 P |
| stats读、写，各一份 | 1024 C(N−1) | 每个非首步，双Q共256行×FP32 scale |
| 最终O读 | 131072 C | 每个work tile双Q、D128、FP32 accumulator |
| correction读、写，各一份 | U | 条件执行体，读写相同O元素；未知量 |

源码证据：`flash_fwd_sm100.py:3353–3392` score load/drain，3421–3426 scale写，3458–3473 P写及发布；3608–3617 scale读与warp ballot，3623–3627条件body及release；`correction_rescale` 的3847–3854 TMEM读、乘scale、写；末O路径3679之后。已保存源码的 `softmax.py:465–488` 包含硬件max后的更新逻辑。

令原始NCU字段为R=raw_LDT、T=raw_STT。若同一未知归一化系数f把这两个raw计数映射到上述logical bytes，则相减消去stats和U：

`f=(98304 W + 131072 C)/(R−T)`。

**两shape的精确分数结果都是256。** 这是独立模型与当前观测的闭合关系，不是NCU官方“byte”字段定义，不能无说明把所有raw TMEM数值乘256当成确定的物理流量。保持原始字段供以后复核。

在f=256假设下，`U=256*T−32768W−1024C(N−1)`；再除以全部body执行时单向流量`131072C(N−1)`得到按O数据量加权的执行比例。

| S | C | N | raw LDT | raw STT | f | U（每方向logical B） | 模型推算body比例 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 170100 | 26600 | 1329 | 19077844416 | 5489287616 | 256 | 210690359296 | 4.550457% |
| 510300 | 79760 | 3987 | 167839062848 | 45685027648 | 256 | 949487321088 | 2.278541% |

将推算U代回读式`131072W+stats+finalO+U`也逐整数精确匹配`256R`。两次闭合提高了模型的可信度，但不能独立排除遗漏路径恰好相抵、计数范围或归一化解释错误。每warp由ballot决定执行，且不同warp/stage可能不同；此比例不能解释为“多少CTA执行过一次”。

`TMEM_MODEL_AUDIT.json`保存完整整数、输入SHA和两个固定策略的预测raw值。接下来应在**未插桩**固定skip/execute变体用同两个计数器验证：skip中U应为0，execute中U应为131072C(N−1)，其余MMA/TMA数量不变。globaltimer探针只能补selected warp局部flag，不能替代全grid事件计数。

## 为什么自然 correction 较少

`flash_fwd_sm100.py:3079` 对E4M3设置阈值`log2(448/256)=0.8073549220576041`。P使用固定2^-8 scale、max_offset=8。`softmax.py:482–486` 中，如果本轮新最大值带来的scaled log2增量未超过阈值，保留旧row_max并令acc_scale=1；直到增量越过阈值才进行rescale。随后correction的`vote_ballot_sync(scale<1.0)`决定该warp是否执行O读乘写。

因此存在新局部最大值，并不意味着本步一定执行O correction；固定MXFP8 P scale允许在有限范围内延后更新。长S中模型比例更低与此机制相容，但当前只观察normal、seed0输入，不能推广成所有数据分布的固定跳过率。

主代理首轮S170100的普通主核最佳时延（此文未重新采样）为native251.994840ms、force-execute301.404695ms、force-skip247.863711ms。这给出当前输入上的原生→全跳过约1.67%吞吐提升，而全执行约多19.61%时延。自然路径收益较小与模型推算的稀疏body执行相容；不能把“强制全执行很慢”直接等同原生路径的瓶颈占比。最终应以已归档同批结果、干扰标记和固定策略计数器为准。
