# 下一步实验分叉

状态：设计，未新增GPU变体。QK0后移等待的双shape初步NSYS最小值均改善约6.4%，最终结论必须以本目录正式结果和计数器审查为准。

第一条分支是把同一等待放置修改单独应用到正确LP-FA4：恢复原row_max、exp、row_sum、P计算和原生O correction，保留相同输入量化与launch配置，先验证非对齐shape的逐位/参考精度，再测两个H40长度。这能区分当前诊断暴露的提交气泡，在真实softmax下是否已被其计算时间隐藏。不得直接将本目录的数学诊断作为优化后的正确FA提交。

第二条分支是检查QK1后的对称气泡。在保持完整score-drain的constant-P control上，QK1写S1列128..255、读QK1 scale96..103；下一轮PV0读P0列32..63、写O0列256..383、copy PV0 scale64..71，地址不相交。候选将QK1等待移到下一轮PV0之后、下一QK0 scale copy之前。与QK0方案不同，它跨越循环边界，必须单独处理前一轮phase、首轮没有待延迟QK1以及最后一轮的drain；不能直接删除循环末尾等待。

候选偏序：首轮不补前轮wait；后续每轮PV0后等待上轮QK1的旧phase，PV1后等待本轮QK0；循环后显式等待最后QK1。每个QK仍有一次完成观察。原K/V consumer_release均须保持TCGen05Mma commit，且核对SMEM stage复用和下一persistent tile，不能改为不追踪异步MMA的普通arrive。需先建立事件序列模型，再做完整SASS/数值/动态工作量验证。该设计尚不代表完整合法性证明。

第三条分支针对剩余供给瓶颈：在固定MMA规模、次数和数据类型的微基准中，分别改变可在途MMA数量、scale copy频率、SMEM供给和TMA填充，测实际TC/SMEM活动及elapsed周期。当前102400 B/逻辑步与128 B/cycle假设只能给出读需求800个等效周期，不能直接宣布SMEM饱和；尤其要区分MMA/UTCCP读端与TMA写端。读取实际wavefront和峰值指标后，仍需对照才能归因。两个目标shape的原内核继续保留，不能用微基准替换其性能结果。

若制作新MMA角色流水探针，应只取少量步骤和一个lane，对照无探针版本，检查寄存器及局部内存开销。图中区分“发射/等待程序区间”和“异步Tensor Core真实活跃时间”，不能把MMA提交的短跨度当成MMA全部执行时间。
