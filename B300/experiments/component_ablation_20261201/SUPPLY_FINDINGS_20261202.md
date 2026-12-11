# 1CTA MXFP8：MMA、SF搬运与消费依赖

这轮是LP-FA4内部供给能力校准，不是重新运行完整FA的成绩。两个H40 shape均已有正式FA和诊断对照；最近匹配批次、关闭探针、预热10次、每批正式2次的主kernel最小设备时长如下：

| Shape | 完整FA原等待 ms | 完整FA后移等待 ms | constant-P原等待 ms | constant-P后移等待 ms |
|---|---:|---:|---:|---:|
| (1,40,170100,128) | 252.868874 | 254.001499 | 208.668526 | 193.692960 |
| (1,40,510300,128) | 2512.226325 | 2590.044364 | 2162.204637 | 2023.238304 |

constant-P两列是改变数学的诊断，不是正确FA成绩。证据见lp_mma_probe_cpu_v3/RESULTS.md；没有将本轮微基准的周期冒充成FA时延。

## 预驻留MMA

独立匹配LP的cta_group::1、M128×N128×K128 block-scaled MXFP8，SS为SMEM A/B，TS为TMEM A和SMEM B。每组四条K32 MMA，所有MMA累加到最终检查的非零、非均匀输出。grid148实测148个不同SM，block512、dynamic SMEM190464B、TMEM512列；另测grid1和最小SMEM。

连续提交的拟合服务斜率两条路径均约256 cycles/K128，即2×128³/256=16384 FP8 ops/SM-cycle。LP每个双Q/KV逻辑步有四组，1024 cycles的计算预算与先前实际TC活跃计数相符。batch1每组等待时约SS633/TS603 cycles；批量增大后固定提交/完成成本被摊薄。这个固定项不是单条barrier的独立延迟。

资源占用提高到LP相同动态SMEM没有显著改变预驻留曲线。此结果说明操作数已就绪时，两类输入可以支持约256 cycles的服务率；不能因此排除完整流水的SMEM/TMEM竞争，也没有覆盖GMEM→SMEM供给。

## SF刷新：同一机器码内切换目标路径

第一阶段同一SS或TS kernel以runtime开关选择SF常驻或每组两次`4x32dp128bit`复制，每组从SMEM读取1024B。SS拟合斜率从256增至284 cycles，TS仍256，但每批固定项增加约93 cycles。小批次的SF发布成本依然存在，不能说TS里的SF完全免费。

随后增加目的地址对照：live复制到随后MMA消费的SF地址；scratch仍复制同样数据、同样次数，但写到不参与MMA的临时区域，并在计时外检查其最终全部word。每个SS/TS的三个性能模式共用同一函数机器码，保留相同MMA、资源、descriptor、提交与等待。

| 路径 | 常驻SF cycles/组 | 复制至scratch cycles/组 | 复制至live SF cycles/组 |
|---|---:|---:|---:|
| SS：SMEM A/B | 256.000 | 271.999 | 284.000 |
| TS：TMEM A、SMEM B | 256.000 | 256.000 | 256.000 |

SS中，保留复制流量但移除直接消费关系后，服务增量从28降到16 cycles。两者之差约12 cycles与live目的地址及后续消费关系相关；该对照尚未独立排除TMEM地址映射自身的影响，不能将12命名为纯RAW依赖延迟。剩余16 cycles属于该复制路径及其资源竞争，**不能直接命名为纯SMEM端口耗时**。TS没有相同的持续斜率损失，但live/scratch每批固定项分别比常驻增加约92/82 cycles。

这表明QK型SS与PV型TS的供给行为不同。不能用一个总SMEM字节数、假定带宽，便把所有经过SMEM的数据串行相加；复制和计算可以部分重叠，目的地址依赖也影响成本。也不能将独立基准中两个SS的2×28 cycles直接加到完整FA逻辑步上，完整流水的阶段交错、地址复用、生产者与TMA竞争尚未包含。

## 校验与证据边界

三组实验分别有96/288/384条smoke正式记录、192/384/576条性能矩阵正式记录；所有warmup与正式输出逐元素精确通过，包含不同输入pattern、scale、相邻组交替scale和scratch最终内容检查。每配置10次预热、2次正式。设备clock64仅覆盖提交循环及最终完成等待；每个launch取最慢CTA区间，再在两次launch间取最小值。完整样本保留。

静态审计检查全部计时控制流，包括编译器放到函数尾部的trywait/nanosleep慢路径；无local spill，无目标外的GMEM/显式SMEM加载或存储、TMA、softmax。异步MMA自身的SMEM读取一直保留。

动态counter中各臂均为303104条MMA、317827579904 FP8 ops。SS的MMA A/B各9699328个SMEM wavefront；TS A为0、B为9699328。刷新SF增加606208个UTCCP wavefront，live/scratch完全相同。NCU实际加载的完整函数机器码逐项匹配编译结果。短NCU捕获的UNKNOWN标签原样保留，仅用于指令/流量证明；周期结果来自通过原监控的正式matrix。没有修改clock/power或控制其他任务，采样不等于绝对独占。

完整FA的低利用率目前仍由多段串联/竞争共同解释：softmax/P生成和O就绪会覆盖或转移MMA等待；去掉这些以后，提交完成与供给问题更显著。本轮补充说明SF发布不能完全忽略，但尚未把所有剩余周期归到单一资源。下一步加入匹配的TMA供给，并继续保留双shape的完整FA验证；完整exp独立消融与严格score-load-only对照仍待完成。

实测图：

![单CTA MMA服务曲线](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_1cta_supply_cpu_v1/figures/single_cta_mma_service.png)

![SF目的地址对照](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_1cta_sf_destination_v1/figures/sf_destination_control.png)
