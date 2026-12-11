# 完整 score exp 的直通对照

独立于 max(x,1) 版本，把全部 score exp 替换为带输入输出依赖的 volatile mov.b32，并让编译器重新产生合法 scoreboard。该对照检查简单 max 运算是否占用其他执行资源、掩盖了删除 exp 的收益。实际 MOV 是否被合并必须查反汇编，不从源代码猜测。

保留原 row_max、scale/subtract、row_sum、P 转换及全部搬运与同步，逐项核对实际代码及动态 MMA/TMEM 工作。O 固定全跳过或全执行，两个 H40 shape 都测。若其他目标外算术被优化掉，则不能作为合格的独立 exp 对照。

这是数学诊断，不是正确 attention。掩码 -inf 可以穿过直通，使 row_sum 为 -inf、最后归一化为零；允许诊断输出为零，但必须验证有限、重复稳定、实际输出写入及目标外运算真实保留，不能用精度通过来描述该臂。

当前状态：已通过 12 个 smoke worker、4 个实际加载机器码门，以及两个大 shape 的 8 组 NSYS 捕获。全部 score EX2 共 256 条静态指令被删除，其他 opcode 数量完全相同。8 组普通计数器、固定 O 动态工作量及全 32 批采样复核均已完成；最终结果见 RESULTS.md 与 summary.json。
