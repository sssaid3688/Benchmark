# 下一步：只省去内部稳态的 stats-empty 等待

这是 CPU 设计，不是已实施的 kernel，也不构成运行时安全验证。母本应是本目录已验证的 `local_scale`：常量 P、scale 本地取 1、O correction 不执行，所有原同步仍保留。范围限定 dense、noncausal、external MXFP8、相同头数、双 Q 的两个 H40 长序列。

## 比整体替换 stats 协议更小的一步

下一实验可以先保留 correction 角色、所有 stats-full named barrier、所有 stats-empty **release**、P+O 到达份额、Sready、score-drain、first/final 和 persistent 交接，仅省掉 `softmax_step` 中内部稳态的 `pipeline_sm_stats.producer_acquire_w_index_phase`。

保留 `is_first=True` 的 acquire；非首步只在 `n_block==0` 时保留 acquire。当前 dense 循环是从 `N−1` 递减到 0，所以这个条件保留最后一个 KV 步。该阶段仍无条件返回原来的 `sm_stats_producer_phase ^ 1`。外层每个 work tile 开头的 acquire、最后 producer-tail acquire 以及 correction 的 release 次数都不改。

不能把删除最后一步等待也包含进来：最后一步后紧接着写最终 SMEM row_sum、再次 arrive 同一 named barrier；没有下一轮 Sready 来限制推进，必须另行保护。

## 需要核对的依赖论证

令 `A_s(j)` 为 softmax stage s 第 j 个处理步的 stats-full 到达，`C_s(j)` 为 correction 消费同代事件完成。处理顺序 j 与 K block 索引相反。

1. **内部 named barrier 的代际复用。** 对 j≥1，原有 P+O gate 要求 `C_s(j) → PV_s(j)`；原 MMA/别名协议要求 `PV_s(j) → QK_s(j+1) → Sready_s(j+1) → A_s(j+1)`。因此，即使省去该步的交叉 empty 等待，下一次 arrive 前，本 stage 的上一代 named barrier 已被消费。该论证依赖真实源代码中的 P+O 份额和 MMA 完成边，不能只凭图中节点名称判断。
2. **第一步。** 第一 PV 使用初始 O 许可，不依赖 `C_s(0)`，所以上述推导不覆盖 j=0。两 stage 的 first acquire 原样保留。
3. **尾步和最终 row_sum。** 最后一步的 empty 等待原样保留，确保最后一次 correction/尾部 token 已消费后，才写最终 SMEM stats、进入下一代 named barrier。
4. **empty phase。** correction 的 release 数、位置和 producer 的 phase 翻转全部保持。每 work tile 每 stage 仍有 N+1 个 release 与 N+1 次 phase 翻转。省去的是中间观察，不是更改事件数。末步后的下一次 release 又依赖尚未发布的 final stats，必须核对它不会在末步 wait 前跨过两代，使奇偶等待失效。
5. **persistent 交接。** work tile 开头和 producer-tail 的 acquire 仍等待 final stats 已被读取；最终 O 等待、归一化、输出及 O ownership 交还不动。
6. **数据生命周期。** 这只能接在 local-scale 之后：内部 scale TMEM payload 已不存在。P/S/SF 的别名保护、P store/fence、MMA 与 TMA/SMEM 释放完全不改。

`check_interior_wait_model.py` 只检查这一抽象 DAG 的代际偏序和边界，不能替代对实际源码 phase、线程参与者、SASS 与运行结果的审计。

## 实施后必须通过的门

- 独立源码副本；diff 只允许修改上述一步 acquire 的执行条件，不修改 release 或 phase。
- 127/129/257/8193 覆盖 N=1/2/3 和 persistent 多 tile，至少多个 seed、重复调用；与 local-scale 母本在同一组量化输入上逐位一致。
- 检查实际源代码选择的小 shape 特化，不能一律要求48条静态MMA。两个目标长shape必须匹配各自审计的完整双Q cubin。
- SASS 明确剩余 waits 与新增分支；MMA、TMA、UTCCP、P stores 不能被 DCE，不能新增 local-memory spill。
- `(1,40,170100,128)` 与 `(1,40,510300,128)` 都测主kernel时延和普通counter。动态MMA ops/指令及P写入量应与local-scale相同；不要用插桩版本做NCU。
- 仍是改变FA数学结果的诊断。其收益衡量取消一条跨stage依赖并允许重新排程后的效果，不是单条barrier指令的固定延迟。
