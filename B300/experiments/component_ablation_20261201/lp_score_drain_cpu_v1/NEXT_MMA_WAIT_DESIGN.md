# 下一步：检查MMA完成等待的放置，而非继续删除同一类通知

状态：CPU候选设计，未实施、未运行。母本回到保留score-drain、stats和其他同步的`lp_stats_wait_cpu_v1/overlay_v1/control`。**不得直接叠加到本轮skip_steady_drain臂。** 两种等待可能相互提供保护，不能同时删掉后再看是否死锁。

score-drain消融只减少约1%的周期，TC active仍约67.6%。下一层应检查MMA warp在每次QK提交后立即等待S-full，是否阻止它提前准备/提交独立的下一PV。

## 最小首轮候选：只省去稳态QK0之后的MMA自身等待

控制源`flash_fwd_sm100.py`的2596..2601：提交QK的S-full，然后MMA warp自身等待该stage完成。候选只在原有dense external-MX q_stage=2诊断的steady stage0省去这个观察者等待：stage1等待、prologue、融合跨persistent bridge、phase翻转、commit/arrive都不动。softmax自身Sready等待保留，score-drain双端恢复完整母本。

目的不是允许覆盖未完成的数据，而是把完成保护交给本来就存在、位置更靠后的p0 reader通知，让PV1准备/提交有机会与QK0完成过程重叠。

## 已核对的地址关系与待证明的顺序

同一次逻辑迭代：

- QK0写S0列0..127，使用S1尾部QK0 scale 224..231。
- 随后的PV1读取P1列160..191，写O1列384..511；PV1 scale copy写192..199。
- 上述PV1数据地址不与正在执行的QK0读写地址重叠。布局host编译与实际UTCCP SASS均确认每个scale copy占4列，一组8列。
- PV1后、QK1的scale copy/提交前，原MMA路径仍等待p0通知。该通知来自softmax0在Sready返回、score读取完成/fence之后的arrive，因此应提供QK0完成保护。
- QK1之后的MMA自身full wait仍保留。因此本次候选不改变循环末K的生命周期保护，也不修改任何TMA/SMEM release。

预期的偏序由`QK0提交→MMA立即等完成→PV1准备/提交→p0通知等待→QK1`，变成`QK0提交→PV1准备/提交→p0通知等待（含QK0完成）→QK1`。这是等待位置/重叠实验，不是去掉一个数学组件，也不能把时延差叫作某条wait的纯延迟。

实施前仍必须核对TCGEN05 MMA/copy的异步顺序规则、pipeline_s_p_o commit与named barrier的实际实现。地址不重叠本身不足以证明CUDA执行顺序合法。确认后只在独立副本修改，检查SASS确实只减少目标observer wait及必要控制流，保留所有MMA、UTCCP、P stores和动态工作量。

验证继续覆盖H40的127/129/257/8065/8193、三个seed与20次重复，两个目标大shape都要做同输入对照、10次预热/2次NSYS主kernel样本及普通counter。若这一臂有效，再独立评估stage1或两stage组合；任何更大组合都需重新核对KV release、SF复用和persistent边界，不能从单臂通过推导组合合法。

目前constant-P仍不是纯MMA微基准；保留了P写入、TMA、scale copy、必要交接和最终O输出。后续还需要用保持MMA负载的供给/存储实验区分SMEM带宽、TMEM依赖及指令发射气泡，不能以通知消融无收益直接宣布SMEM或HBM就是唯一瓶颈。
