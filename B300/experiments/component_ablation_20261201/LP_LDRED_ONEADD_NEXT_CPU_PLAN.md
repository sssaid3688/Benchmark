# LP-FA4 下一阶段：正确 max 对照与整段 softmax 替换

这里是已核对当前源码的 CPU 设计，尚未修改源码、JIT或启动GPU。继续使用固定版本 `eea62182ac265dfa264edd5fcc8264d31271124d`，两个H40长shape都测。不要将这个设计当作已测结果。

## 优先做正确数学的 LD.RED 对照

`flash_fwd_sm100.py` 2954–2980同时构造普通 `Ld32x32bOp(Repetition(32))` 与可选 `LdRed32x32bOp(Repetition(32), MAX)`。在3354–3376，未mask的稳态走LD.RED并对4个max结果再求max；masked首KV走普通load。3412–3417分别调用 `update_row_max_precomputed` 或 `update_row_max`。`softmax.py` 465–510显示两者都保留相同的在线max、acc_scale和deferred-rescale阈值语义。

最小源代码对照只在2962附近的LD.RED构造条件加一个独立编译期布尔开关。禁用后复用已经存在的ordinary-load/software-max分支。**不能把 `self.is_sm103` 改成False**，因为它还选择其他架构行为，包括exp实现。

|arm|score加载|max计算|用处|
|---|---|---|---|
|hw32|4次LD.RED x32|4个硬件部分max再归约|原实现控制|
|sw32|4次普通load x32|原软件FMNMX归约|正确数学下的整体LD.RED收益|
|sw64（第二优先）|期望2次普通load x64|相同软件归约|再区分load拆分粒度|

sw64只修改普通atom Repetition64，并通过JIT/layout/精度/SASS证明实际变成2次x64，不能仅因PTX支持就宣称本代码已支持。硬件路径、masked首KV和software路径的layout变化都要单独审计。

这种改动必须重编译，软件归约新增约几十条指令，无法塞进原4个LD.RED位置而不改变代码尺寸、寄存器生存期和排程。它是“相同数学和数据移动的完整实现对照”，不是“只改4条SASS的精确消融”。原函数中初始软件max树可作为结构检查参考，但不能直接跨寄存器复制到稳态。

独立验证要求：

- 小非对齐长度127/129/257/8193，对同一量化输入与原hw32逐位比较并保存误差；若存在浮点max边界差异，要解释并记录，不能沿用旧门。
- 实际loaded SASS确认sw32/sw64稳态不再有LDTM.STAT；score载入覆盖128个f32/线程，软件归约实际存在；MUFU/转换/row_sum未被意外删除。
- 同样的persistent grid148、block512、动态SMEM190464；记录寄存器、spill与其他资源变化。源码调用点不变不等于SASS不变。
- 普通counter确认两shape相同的MMA指令数和FP8 ops、Q/K/V/SF的TMA流量、score/P/stats的TMEM总载荷。实际频率与归一TC active周期必须一起报告。
- 若精度逐位相同，天然O guard结果理应相同；仍建议给每个新编译的binary独立构造exact skip/execute Oguard版本复核，避免其他输入/边界改变跳过率。不把旧PC套到新cubin，使用结构识别并新建门。

## 整段 softmax → add 的诊断设计

最有判别价值的第一版是“保留score加载，去掉稳态max/exp/row_sum数学，P来自每元素S+1”，不先删除score通路。它能判断softmax数学释放后，实际MMA活跃周期和等待是否接近限制。

先从上述sw32构造两个匹配源代码arm，ordinary x32 score加载和全部握手一致：

1. `matched_sw32_native`：保持完整原软件softmax。
2. `oneadd_keep_loads`：保留masked首KV原算法以初始化有限的sum；稳态逐元素P候选为 `S+1` 后原FP8转换，acc_scale固定1，row_sum冻结为首KV的有限正值，row_max统计冻结。保留scale的TMEM写入、stats发布、P TMEM写入、fence、所有acquire/release和pipeline phase。最后输出按冻结sum归一化。这是刻意改变数学的诊断，绝不通过原FA精度门宣称正确。

让P真正依赖每个score可以避免QK和score load被DCE；需要 `add.f32` 的volatile/has-side-effects user-op时，沿仓库现有inline-asm封装写法实现并审最终SASS。不能使用 `S*0+1` 这样的表达式后仅凭源码声称保留了load。`S+1` 会改变P值分布、功耗和频率，故还需cycle计数，不能把所有毫秒变化都称为softmax成本。

这里“add”是每个score一次加法，另保留FP8转换；不是每warp一条add，也不是完全没有softmax角色工作。初始maskedKV仍有完整softmax。这样首KV保留原masked行为，稳态没有需要清理的-inf填充。q8193的65个KV块可用来检查初始化、稳定性和大循环前的有限性。

每个source arm再配固定O skip/execute两个binary策略。oneadd的acc_scale=1时，execute对O乘1而skip不执行，正常应产生逐位相同输出；这同时提供有用的功能交叉检查。native的skip仍改变数学，分别记录。比较同一个固定O策略下native→oneadd，才回答softmax数学影响；不同O策略的增量单独解释。

如果oneadd_keep_loads仍远离TC理想服务预算，再做`oneadd_bypass_score`：继续保留QK实际MMA和score-ready/score-reuse握手，但有意删除score读，使用明确初始化的常数P。这是第二层TMEM/softmax角色对照，必须明确少了score TMEM流量，不能拿它冒充仅删除max/exp。

最后“只保留两次MMA”也不能字面删除必要TMA、SF搬运、P发布和消费者释放。应逐层报告残余工作：输入TMA及SMEM读取、UTCCP/SF、P TMEM供数、输出回读、队列等待。只要QK结果不再被使用，编译器可能删QK；必须以实际MMA counter保持为硬门，而不以源码仍有函数调用为证据。

## 判读边界

各组件NP或MOV变体保留原fixed schedule；源代码whole-oneadd会改变编译器排程与寄存器，因此两种实验回答不同问题。前者估计原排程内移走功能工作后的影响，后者估计整个数学链简化后的可达行为。将性能、actual频率、每逻辑步elapsed/TC active/TMEM active周期与新流水采样一起看；重叠资源的active百分比不能直接加和。
