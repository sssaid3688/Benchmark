# LP-FA4 单CTA供给上限：下一项独立实验

状态：预驻留MMA阶段已完成，见RESULTS.md与SUMMARY.json；96条smoke、192条正式矩阵记录通过。scale阶段在独立lp_1cta_sf_cpu_v1目录推进，不覆盖本轮证据。

现有mma_microbench.cu使用M256、cluster2、Allocator2Sm、cta_group::2。它的256×batch附近斜率是2SM条件下的结果，不能直接充当LP-FA4 1CTA双Q流水的上限。

第一阶段先匹配每个QK/PV的M128/N128/K128、MXFP8 block-scale和1CTA指令组。分别测SS（SMEM A/B）与TS（TMEM A、SMEM B），不立刻拼接整个attention。采用1SM collective、Allocator1Sm、cta_group::1和对应commit。每次K128必须保留4条K32 MMA；输入与scale布局、实际地址由编译出的描述符和SASS核对。

每个batch内发1/4/16/64组K128 MMA，再commit并等待；iterations使用8/32/128，拟合总cycle对iterations与batch的关系，分别报告观测最小值与全部样本。所有MMA都累加到最终检查的结果，runtime输入字节、scale和batch不得变成编译期零；反汇编计数及动态MMA ops验证工作量。预热10次，计时用同一线程的clock64覆盖循环及最后completion，初始化、填充、读取结果、host循环和kernel启动不计入。

先grid1得到单SM服务曲线，再grid148验证整卡并行条件；不能把grid1的高频/低功耗行为代替整卡成绩。每CTA分配完整512列TMEM，额外测与LP-FA4相同190464B动态SMEM的资源条件，确认实际活跃CTA布局。保持clock/power设置，不操作其他任务，只在观测到空闲后运行。

第二阶段独立增加scale的SMEM→TMEM复制，保留相同MMA、数据和最终输出验证，分别测固定SF与每组重新发布SF；然后才加入匹配KV环形缓冲的TMA输入。这样可区分MMA服务、scale复制及输入供给，而不把本来重叠的SMEM流量简单相加成时延。

需要特别避免一个错误：把QK/PV拼在一起后直接复用原S/P重叠的TMEM地址，却省掉重新发布P。QK会覆盖P所在区域，导致后续PV的数据发生变化。联合实验必须有明确的存储生命周期和正确输出参考，或公开标成改变数据依赖的上界诊断，不能声称保留了原FA所有非目标工作。

判据：若匹配的SS/TS服务斜率已达到实际TC活动预算，而完整FA的elapsed仍明显更高，应继续检查未被覆盖的等待和供给；若加入SF复制或TMA后斜率显著变差，再用相同工作量对照定位相应供给链。当前不能预先指定最终是SMEM、TMEM还是HBM瓶颈。
