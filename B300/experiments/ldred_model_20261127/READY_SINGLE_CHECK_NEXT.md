# 下一步：vector/mixed地址检查与加强图

uniform地址的36-cycle条件校准已完成，见READY_RESULT_CALIBRATION.md；不要重复1024次已完成实验。初版1492次时钟控制、两个失败原型、4次间隔smoke均已归档。当前没有待运行GPU任务。

1. 模型有11个检查节点，其中6个是vector/mixed地址。可从未运行过的ready_single_check_source编译原型检查其`[R21+UR6+0x2bc20]`形式，设计匹配地址来源和phase生存期的独立对照。不能直接把uniform36赋给这些节点。
2. 必须保留producer到首个wait观察至少2的探针范围。间隔1的紧邻clock对照未捕获结果等待；移动SEL到1时假状态失败。稳定phase来源单独修改仍失败，间隔2/3修复该测试支架，但不建立普适scoreboard规则。
3. 新实验在GPU正式启动前冻结训练/留出、容差、二进制修改范围；校准训练后再冻结数值并启动留出。保留所有输出；失败时应先保存完整buffer再报错，改host后必须验证设备指令完全不变。
4. 原生分支、寄存器来源、混合负载和时钟状态的迁移仍要分别检验。禁止使用完整FA运行时间或cycles拟合常数。
5. 旧ready0资源闭包已达固定点；当前uniform36加强图尚未重做闭包。不要把旧图的固定点标志自动传播到新图，也不要复用已撤回的61-derived约束。

不重跑被隔离的globaltimer+NCU SourceCounters；不把任何新微基准的通过当成完整FA最大瓶颈已证明。
