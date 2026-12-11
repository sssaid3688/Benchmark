# 下一层：score-drain 通知与 MMA 自身完成等待是否重复

状态：仅CPU源码分析，未实现或执行这个变体。母本为`lp_stats_wait_cpu_v1/overlay_v1/control`，即保留内部stats-empty的constant-P/local-scale/Oskip版本；不叠加无收益的内部等待改动。

内部stats-empty消融没有释放周期。接下来独立检查MMA warp等待softmax的score-drain named barrier：其原作用是保护被score读者占用的S尾部，随后供对侧QK的scale覆盖。constant-P稳态没有score读取，但这对跨warp通知仍存在。

## 地址与现有完成链

控制源文件`flash_fwd_sm100.py`：S0=0..127、S1=128..255，P0=32..63、P1=160..191；QK scale从对侧S尾部96/224开始，PV scale从64/192开始。P/S本身的重叠未消失，因此每轮softmax Sready等待及P写入保护不能删除。

MMA稳态每次提交QK后，在2599行显式等待该stage的S-full完成。下一stage的QK scale copy位于2553..2563。于是：

- QK0(j)完成 → MMA自身S0-full wait返回 → 在S0尾部写QK1的scale。
- QK1(j)完成 → MMA自身S1-full wait返回 → 下一轮在S1尾部写QK0的scale。

稳态没有score reader，P写在上述尾部之外。这里的候选是省掉重复的“score reader已结束”通知；不是省掉QK完成等待，也不改SMEM生命周期、MMA次序或P/O许可。

## 两个named barrier的索引不同

令j=0为当前work tile的首KV，j=N−1为末KV。现有匹配关系为：

| barrier | softmax arrive | MMA消费 |
|---|---|---|
| p0 | S0(j)读完；首persistent tile的j=0不arrive | 同tile QK1(j)之前；首persistent tile的j=0不等待 |
| p1 | S1(j)读完 | QK0(j+1)之前；末j的通知在下一persistent tile的QK0(0)之前消费 |

不能给两个stage套相同的“保留first/last”索引。特别是p0是同j，p1跨到j+1，末尾还跨persistent tile。

## 建议最小改动

只在external_mx、blockscaled、q_stage=2、dense/noncausal/nonlocal、无split-KV/sparsity的constant-P诊断中启用：

1. MMA prologue的两个named barrier保持原样，保留跨tile保护和首KV真实score读取。
2. MMA稳态stage0：只在i=0时保留p1等待（它消费首KV S1）；i>0跳过。
3. MMA稳态stage1：跳过p0等待（其对应S0(j≥1)已无score读取）。
4. softmax stage0：仅is_first时保留原p0 arrive条件，包括原有is_first_persistent例外；稳态不arrive。
5. softmax stage1：仅is_first或n_block==0时保留p1 arrive，其他内部steady不arrive。

全部TMEM fence暂时保留，以免同时测到fence删除。所有stats、Sready、P/O、MMA自身S-full、TMA/SMEM保护和首尾O epilogue不动。P存储次数、两个MMA、scale搬运必须保持。

p1首/末在N=1时是同一次事件，必须只arrive一次；N=2没有可删的p1内部通知。p0首persistent tile的首KV例外必须延续。需要按N=1/2/3/4/64/65和多个persistent tile逐事件核对retained arrive/wait序列，再检查不存在两代通知超前。

## 实现前与运行门

这仍是候选依赖论证，不是CUDA同步合法性的完整证明。实现前必须逐一核对scale实际占用列数、P0/P1存储范围以及named-barrier尾部是否还有其他参与者。若任一条件不成立，应调整或放弃该候选，不能直接删除调用后长shape试跑。

实现后核对实际SASS的变化范围、MMA/UTCCP/TMA/P store及spill；先用H40的127/129/257/8065/8193、3个seed和重复调用验证有限性、诊断母本逐位一致、persistent相位。之后两个目标长shape均测10次预热/2次NSYS主kernel样本，并验证实际MMA和TMEM工作量。计数与时间分开解释，不把源代码通知次数等同于硬件poll次数。
