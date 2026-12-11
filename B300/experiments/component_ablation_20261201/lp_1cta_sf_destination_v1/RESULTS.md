# 单CTA SF供给：复制目的地址对照

所有模式使用同一SS或TS函数机器码，runtime开关控制目标SF路径。MMA都是M128×N128×K128、1CTA MXFP8，每组四条K32指令；不是完整FA。动态SMEM190464B，block512，grid148使用148个不同SM；另测grid1及33920B以验证资源条件。

预热10次、正式2次，取每个launch最慢CTA的内部周期，再取两次最小值。先按8/32/128个iteration拟合，再按batch4/16/64拟合服务斜率与固定项。clock64只围住MMA/SF提交及最后完成等待，不含初始化、输出校验、host或launch。固定项不是某条指令的独立延迟。

| 输入路径 | SF模式 | 连续服务 cycles/K128 | 每批固定项 cycles | 相对常驻的服务周期增量 |
|---|---|---:|---:|---:|
| SS | 常驻 | 256.000 | 434.007 | 0.000 |
| SS | 每组刷新live SF | 284.000 | 496.986 | 28.001 |
| SS | 每组复制至scratch | 271.999 | 500.024 | 16.000 |
| TS | 常驻 | 256.000 | 391.011 | 0.000 |
| TS | 每组刷新live SF | 256.000 | 483.009 | -0.000 |
| TS | 每组复制至scratch | 256.000 | 473.006 | -0.000 |

smoke正式记录384条、矩阵正式记录576条，所有输出与host逐元素精确一致，所有warmup也校验。smoke包含交替SF验证，交替组实际使用不同scale。 scratch模式还在计时外检查全部scratch目标word。

反汇编核对每组4条MMA、目标路径2条4x32dp128bit UTCCP，完成等待和资源共用；无local spill。额外CFG审查遍历到函数尾部的trywait/nanosleep慢路径，不把它漏出计时解释。初始化后的SF源SMEM只读；live/scratch地址均避开累加器和TS A。

每次counter的MMA ops=317827579904、tensor指令=303104。SS的MMA A/B各9699328个raw SMEM wavefront，TS的A为0、B为9699328；所有模式相同。SF-copy wavefront从常驻0变成刷新606208，正好是每组8个wavefront，即两次512B源读取。全部NCU实际加载函数字节与编译结果一致、3 passes。

短NCU捕获有的监控eligible=false（进程不足2秒或采样不足），原标签保留；它们只用于工作量/机器码身份核验。清洁周期来自已通过原监控的matrix，不能用NCU整kernel active比例代替内部loop占比。未修改clock/power或操作其他任务。

因解释：这条曲线刻画操作数预驻留、单一MMA累加链的供给。SF刷新有目标地址运算和路径指令；同一机器码避免重编译寄存器差异，但测到的增量仍是整个SF发布路径，不是单条UTCCP纯延迟。它不能直接量化完整LP流水中被覆盖的比例，也不能把局部成本线性加到两个FA shape的时延上。
