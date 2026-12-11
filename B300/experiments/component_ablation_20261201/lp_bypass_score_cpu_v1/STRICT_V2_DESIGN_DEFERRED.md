# 严格算术保留方案：仅设计，未实现

实际v1编译把128次`0+1`折为FP32常量1，FP8 pack也由64次折为1次；所以该结果按宽constant-P诊断解释。

仅增加一个runtime zero=0参数还不能保证128个相同ADD不被CSE或移到KV循环之外。考虑过给两臂共同增加`fma(runtime_zero, varying_KV_score_tag, input)`再接原`+1`和FP8转换：control的input是实际score，bypass是0；动态zero在运行时等于0，tag随KV/score改变，使编译器难以证明相同值或外提。两臂需要完全相同ABI、独立gate与实际SASS/DFA检查。

该方法每score引入额外FMA和tag计算，会显著改变共同开销与可能瓶颈。因此主任务明确暂不实现，不增加任何overlay、参数链、smoke或GPU队列。此方案不能当作已经完成的严格读取消融。

当前优先级是原v1宽constant-P的双shape实际计数/性能以及row_sum探针R/W/T结果。宽诊断可检验去掉大部分softmax/score读取后TC是否上升，但不能把差值归为孤立TMEM读取成本。
