# TMA 供数、流水深度与双 Q 块复用：实测结论

完整LP-FA4的两个目标shape始终是(1,40,170100,128)和(1,40,510300,128)。本报告新增的是独立供数微基准，用于解释瓶颈，不代替这两个shape的整算子成绩。

## 结论

**TMA并不是一个无法覆盖的固定损失。** 匹配一份B供两组MMA复用，并有四个SMEM stage时，高L2命中数据的TMA成本在本对照中几乎完全被覆盖；工作集扩大、实际DRAM读取增多后，仍有额外周期。此前只搬一次、只用一次的结果会高估LP双Q块复用下每组MMA的供数压力。

下表来自展开重复循环后的同机器码配对，单位是cycles/M128N128K128 MMA组。reuse=2每个B stage计算两组，周期除以2；不是两个不同完整FA实现的时延比。

| 路径，四stage | 常驻SMEM B | TMA pool1 | TMA pool256 |
|---|---:|---:|---:|
| SS，reuse=1 | 366.751 | 442.413 | 722.291 |
| SS，reuse=2 | 325.001 | 325.000 | 385.064 |
| TS，reuse=1 | 315.501 | 442.549 | 713.759 |
| TS，reuse=2 | 255.999 | 256.001 | 372.326 |

SS的A/B来自SMEM；TS的A来自TMEM、B来自SMEM。reuse=2在pool1时与对应常驻控制几乎重合。pool256相对常驻仍多约60.1 cycles（SS）和116.3 cycles（TS）。这刻画这套供数流水的剩余代价，不能单独命名为HBM传输延迟或SMEM端口饱和。

SS约325 cycles也不是硬件下限：更早无重复开关的常驻SF发布微基准测得约284 cycles，纯MMA为256。当前控制仍包含双累加器选择、SF发布及stage协议；这些是被保留的真实工作。

## 为什么保留四套结果

1. 原始TMA版：每组搬16KiB B和512B SF。192条smoke、360条矩阵记录通过，发现原始TMA读取量比逻辑载荷每组多512B。
2. SF布局校准：SF盒由16×32改为32×16，host地址间隔也相应变化。六个完整GPU函数字节完全一致；读取计数从17408B/组变为16896B/组，符合B+SF逻辑载荷。又完成192条smoke、360条矩阵及12组计数器。
3. runtime重复循环：reuse=1/2使用同一GPU函数，两个独立输出全部验证。MMA/SF次数翻倍而TMA不变，但SS常驻reuse2仍为358 cycles，内层循环引入了额外控制成本。原始结果保留，不当硬件下限。
4. 展开重复循环：展开q=0/1，以runtime条件控制第二份MMA，同样保持两臂共用机器码。它给出上表。两种复用实现各完成384条smoke、720条矩阵和18组计数器。

总计1152条smoke、2160条矩阵正式记录，另外保留最初单配置的2条记录；所有输出逐元素精确匹配host参考，每次warmup也验证。49组普通NCU捕获包括最初布局对照的1组。各版本原监控标签、短观测不足、失败的首次CPU字节数断言及修正说明均保留。

## 配对与测量边界

每种SS/TS和stage数内，resident/TMA、reuse1/2使用同一个编译函数；切换由runtime参数完成。block512、动态SMEM190464B；grid1和148都测，grid148确认每CTA使用不同SM。没有local spill。stage1/2/4属于不同编译函数，只能解释为整个流水配置的对比。

预热10次、正式2次。每次取最慢CTA内部clock64区间，再取两次最小值；对256/1024/4096个B stage拟合斜率。全部样本、截距和残差保留。区间包括consumer的full/empty等待及最终MMA完成，排除初始化、输出、host循环及launch。producer可能在consumer计时前预取第一个stage，因此截距不是单条指令延迟。

计时控制流审计覆盖尾部慢等待分支；consumer没有显式普通global/shared/local数据load/store或SFU运算，但异步MMA和SF复制仍真实读取SMEM。不能把“源码没有LDS”理解为SMEM没有流量。

## 实际工作量和缓存证据

NCU固定1024个B stage×148CTA。reuse1/2实际MMA指令606208/1212416，FP8 ops 635655159808/1271310319616，SF wavefront1212416/2424832；SS的A/B读计数、TS的B读计数翻倍，TS的A从SMEM读取为0。TMA都为303104条、2560622592B。实际捕获完整函数字节匹配，非目标MMA/SF不存在被编译器删掉的情况。

pool1的L2命中高、DRAM总流量很少；pool256实际DRAM总流量约2.56GB，与TMA载荷相近。这里使用dram__bytes.sum，包含读写，不称为纯读流量。详细数值在各版本RESULTS.md和SUMMARY.json。NCU覆盖初始化/输出且有3次replay，不能用其整kernel时长替代内部loop时长，也不能把它直接绑定另一批性能样本的瞬时频率。原监控不足时只做代码/工作量核验；逐项补充审核另列，不改写原始标签。

## 对完整 LP-FA4 的意义

完整score exp删除已在两个H40 shape、O固定skip/execute分别实测：Oskip的elapsed周期减少约4.4%–4.5%，Oexecute约10.3%–10.5%；Oskip删exp后TC active仍约63%。constant-P加等待后移诊断能到约76%，但正确完整FA没有复现该等待移动收益，局部探针看到等待转移到P/O就绪条件。

本次进一步证实：高缓存命中、足够stage和B复用时，操作数TMA可以被覆盖。因而不能把完整FA余下的所有空闲都归给GMEM→SMEM，也不能仅凭字节数宣称SMEM饱和。长shape确实有更多DRAM读取，功耗限制还可能抵消周期收益；完整流水中score读取、P发布、SF消费、O依赖和buffer归还的相互关系仍需单独核验。

这个微基准只匹配复用次数，没有交替SS/TS、QK→softmax→PV、O correction和persistent调度。不能把独立SS/TS斜率相加预测完整FA，也不将pool1/256冠以两个sequence shape。严格只删除score读取、保留128 ADD/64 pack的完整FA版本，以及QK1跨迭代等待放置仍未完成。

数据文件：`lp_1cta_tma_reuse_unroll_v1/SUMMARY.json`、`RESULTS.md`及`figures/tma_reuse_service.png`；全部四套源代码、机器码、NCU原报告、监控记录和哈希清单统一归档到`lp_tma_supply_evidence_v1.tar.gz`。
