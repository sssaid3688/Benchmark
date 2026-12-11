# constant-P 后仍保留的依赖，以及下一步最小消融设计

状态：2026-12-02 CPU 源码/实际二进制审查；本文件不实施新变体、不启动 GPU。范围限本次 external MX、broadcast B1、H40、D128、dense/noncausal、双 Q stage、constant-P + fixed O-skip。这里的 constant-P 是故意改变注意力结果的诊断，不是正确 FA 实现。

**去掉稳态 score 读取和大部分 softmax 后，当前内核仍不是“只剩两次 MMA”。** 它还执行 Q/K/V/SF 搬运、SMEM→TMEM scale copy、P 写入、MMA 顺序约束、统计与 P/O 握手、persistent 调度和最终 O 归一化/输出。剩余周期不能直接归为其中唯一一项。

本次实际 wide 变体的稳态循环由 235 条变为 63 条指令：4 条 `LDTM.x32` 和 128 条 FADD 消失，64 条 FP8 pack 折为 1 条，但 4 条 `STTM.x8`、scalar stats store 和原握手仍在。全函数 48 条 MMA、24 条 UTCCP 的机器码序列与父 oneadd 完全相同；静态相同本身不能替代动态计数。[实际二进制审计](actual_v1_audit.json)

## 1. 当前哪些边必须保留，哪些只是当前协议的实现

下列行号均指本次冻结的实际 [constant-P overlay](overlay_v1/oneadd_zero_bypass_score/lp_fa4/cute/flash_fwd_sm100.py)，不与原始源码行号混用。

| 依赖 | 源码证据 | 当前必要性 / 可重构边界 |
|---|---|---|
| QK 完成 S → softmax 写 P | 362–381、3354、3377–3382；P 为 S 起点 +32 列 | S0 位于 0–127，S1 位于 128–255；P0 位于 32–63，P1 位于 160–191。**P 与 S 写地址重叠**。即使不读 S，仍不能在本轮 QK 完成前写 P，否则 QK 会覆盖 P。Sready 不能简单删除。|
| 上轮 PV 读 P → 下轮 QK 覆盖 S/P | 2437、2485–2493、2520–2523、2582–2602 | 当前按 PV0(j)→QK0(j+1)→PV1(j)→QK1(j+1) 排序；这个顺序和完成握手保护 P 读写生命周期。若改成独立 P 存储，需要重新设计布局、容量和所有消费者。|
| score-drain → 对侧 S 尾部可写 QK scales | 2135–2156、2543–2564、3383–3398 | QK scales 分别从列 224、96 开始，复用对侧 S 尾部。删除 score load 后，原来的“等待 reader 读完”工作已消失，但当前 named-barrier 的到达/等待仍成对存在，并携带 QK 完成之后的顺序。只删一端可死锁或破坏复用保护；可合并与否要另证。|
| QK 与下次 PV scale 存储复用 | 2153–2156、2599–2602 | PV scales 起点为 64、192；MMA 在 QK commit 后自行等待 S-full。该等待约束 MMA 角色本身，不能替代独立 softmax 角色的 Sready 等待。|
| 常量 P 写入 → PV 可读取 | 3473–3488、2437 | P 并非初始化一次后永驻：QK 每轮都会覆盖相交区域。4 次 P store、TMEM store fence 和 P release 仍有实际作用。|
| P 与 O 两方许可 → 下一 PV | 1259–1269、2437、3641 | barrier 消费者组包含 softmax 和 correction。fixed O-skip 跳过 O body，**没有删除 correction 的到达份额**。不能直接删 correction loop 而保留原期望计数。|
| stats 值、stats-full/empty 往返 | 3421、3430–3444、3491、3621–3646 | 当前 steady scale 确定为 1，仍进行 TMEM scalar store/load、stats named barrier、反向 stage empty release。对 constant-P+Oskip，值搬运在算法上冗余；这些同步是当前实现的协议，存在进一步配对重构的候选，但还不是已证明可删。|
| TMA 完成与 SMEM 最后一次消费 | 1221–1258、2428、2507–2510、2517、2607 | Q/K/V 仍是动态输入，两 Q stage 共享 KV；等待保证到达，release 保证异步 MMA 不再读取后才允许覆盖。constant-P 不会使 K/V、SF 搬运自动消失。|
| first/final 与 persistent O 所有权 | 3140–3142、3253–3260、3285–3286、3543–3546、3606–3614、3663–3722 | 首 KV 仍原样计算；最终 row_sum 写 SMEM，correction 读取并等待最终 O 后归一化/输出。最终 O consumer release 还向下一 work tile 交还 O。不能用“steady O body 不执行”推导这些边可以省略。|

steady stats-empty 的准确配对为：`empty0(j) ← corr1(j)`；`empty1(j) ← corr0(j+1)`。它等待的不只是某一次 O body，还包括 correction 的顺序及另一 softmax/MMA 路径。初始化和尾部使用特殊 token，不能套用稳态索引。详细源码依赖图见 [stats-empty 模型](../lp_timeline_probe_cpu_v2/STATS_EMPTY_DEPENDENCY.md)。

## 2. 下一步最小、可审计的分层实验（仅设计）

**先分离值通信，再改变协议。** 所有新臂应使用独立源码副本、独立编译与 gate，不修改已经运行的 wide 变体。

### A：只去 steady acc_scale 的 TMEM 往返，全部握手保持

以 constant-P+Oskip 为控制，softmax 不再执行 steady scalar store；correction 用本地 `Float32(1.0)`，不执行相应 scalar load/fence。初步版本保留所有 stats-full/empty、P+O、score-drain、Sready、first/final 路径和 barrier 参与者/次数；仅删除专属于被移除 scalar 操作的 fence，P store fence 保持。若重编译同时折叠 ballot/常量比较，应在实际 SASS 中列出，并称“stats 值通路”消融，不称仅一条 load 消融。

这能先回答：当前每轮搬运已知常量 1 的标量通路有多少可见成本。它不回答跨 stage 等待本身的成本。first/final 仍按原诊断输出，要求与 constant-P+Oskip 控制逐位一致；不能拿 FA golden 正确性作为这个诊断的门。

### B：配对移除 steady stats-full/empty，重新定义 correction 的推进事件

建议先评估一个保守中间结构：**保留 correction 角色及其 P+O 到达份额；steady correction 直接等待对应 stage 的 Sready 完成，再发布 O-skip 许可。** softmax 和 correction 双端共同移除 steady stats named arrive/wait、scalar 通信、stats-empty acquire/release。这样不用第一步就改 P+O barrier 的期望消费者数量，也保留“PV 已结束后方可宣布 O 可用”的完成链；代价是 correction 新增/保留一个直接 Sready wait，因此它衡量的是协议替换，不是理想无等待版本。

此设计尚有下列必须先证明的条件，**不能直接删调用后运行**：

- 按 stage 证明选定的 Sready 确在对应旧 O 的 PV 写完成之后、下一 PV 消费 O 之前。B 是依赖重排组合，不能把 B−A 时延差称为纯 barrier 指令成本。
- 两个 Sready 观察者（softmax、correction）必须使用同一正确 phase，且在下一轮覆盖前消费本轮事件；要证明没有漏过奇偶代际的可能。P+O gate 是否足以阻止 producer 超前，需要按循环回边逐步证明。
- first-stage1 的原 empty token 并非在 first-stage1 wait 后立即发出，而由下一 steady corr0 发出；尾部另补 stage1 token（3646）。若删除 steady release，必须重新配对这些边界 token，不能留下原 first acquire 等待不存在的释放。
- 每 work tile 的最终 SMEM row_sum 仍需要完整发布/读取/复用握手。保留 first/final **输出与数据生命周期**，不等于可以原样保留旧 phase 增量：原来每 KV 翻转 stats phase，减少事件数后要重新列出 initial/first/steady/final/next-tile/producer-tail 的状态表。
- 保留 correction 初始 O 许可（3543–3546）、最终 O-full 等待/epilogue/归还（3694–3718），以及 QK/P/S/SF 的现有别名防护。若进一步删除 correction 角色，必须另外拆出跨 work tile 的 O 所有权交接，范围更大，暂不纳入本层。
- 保持当前 S0/S1 sequence（若该特化启用）、score-drain 到达/等待及 MMA 自身 S-full wait。不得借“stats 已删”把这些独立边一起删除。

只有该状态表通过独立 CPU 审查，才值得准备独立 smoke；目前没有完成这份合法性证明。

## 3. 后续证据要求与判断边界

新方案实现后，先检查实际 PTX/SASS 的 QK/PV、P store、SF copy、资源和同步变化，再运行独立的输出身份/有限性/重复性门。首块、尾块与 persistent 多 work tile 都要覆盖；已有 127/129/257/8193 测例可作为起点。尤其 N=1 的没有 steady 路径、N=2 的首尾相邻不能省略。

H40 两个目标 S 的普通主核时延与计数仍应分别测量；不使用 globaltimer 变体做 NCU。动态 MMA 工作量必须保持原归一化量（当前报告为每 logical 双Q/KV step 1024），P 的写入量、TMA/SMEM 工作不能被 DCE。stats raw 指标对 x1 有独立计量粒度，使用前后原始差额，不能无条件乘 256 当逻辑字节。

若 A 有收益而 B 无新增收益，说明统计值通路在该实验中更可见；若 B 进一步减少周期且动态 MMA 不变，才支持现有 stats 协议暴露了额外停顿。若时延变快但归一化周期不变，应同时检查有效频率，不能全归因于删除等待。即使两者均有收益，也不能把余下约 520 个归一化周期直接命名为某条 SMEM/TMEM 瓶颈：该差值不是可相加的逐组件服务时间。

本文件新增内容仅为依赖说明和实验设计，未新增源码、构建物或 GPU 运行。
