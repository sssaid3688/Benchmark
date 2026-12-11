# LP-FA4 MXFP8：两个 H40 长序列的阶段性结论

状态：实验继续进行。全部性能 shape 为 `(1,40,170100,128)` 和 `(1,40,510300,128)`；不能用此前 H16 的数字替代。固定源码版本为 `eea62182ac265dfa264edd5fcc8264d31271124d`。下文区分正确 FA 性能、改变数学的诊断消融、普通硬件计数器和插桩流水。

原生实现、O强制全执行、ordinary-load/software-max对照保持FA数学，并通过各自所列的数值验证。O强制全跳过、冻结row_sum、exp/P转换替换、wholeoneadd、constant-P bypass均属诊断：有限输出、重复一致或与同一个诊断基线逐位相同，不等于正确FA。下文不会把这些诊断的较小时延当作正确FA吞吐量。

## 正确 FA 基线与 O correction

LP 使用 broadcast B1、external MXFP8、1CTA 双Q、persistent grid148、block512。双Q并不是2SM版本。SM103使用硬件exp；实际机器码存在 `LDTM.STAT.x32.MAX.F32`。P 的前向scale是固定值，没有每32元素动态amax可供删除。

下表来自同一套精确 O 条件分支消融。预热10次，每批2个主核样本，取本批最小值；计时来自 NSYS 的 GPU kernel 起止时间，不含量化、初始化、JIT、主机循环或等待。

| S | 原生O策略，ms | 强制全跳过，ms | 强制全执行，ms |
|---:|---:|---:|---:|
| 170100 | 251.994840 | 247.863711 | 301.404695 |
| 510300 | 2513.253485 | 2441.706494 | 2853.168627 |

原生与全执行输出逐位相同；全跳过改变FA结果。移走的只是条件体内O读取、缩放、写回及其局部fence，stats等待、scale加载、ballot和pipeline释放仍保留。不能将这张表解释成整个correction角色的开销。短shape原生与全跳过的差异小于单批样本间波动，不应宣称精确稳定的1.6%净收益。全部样本、误差及原始证据见 `lp_fa4_comparison/lp_guard_evidence_v1/RESULTS.md`。

固定skip/execute计数器进一步表明：按 `(native−skip)/(execute−skip)`，原生O条件体的工作量约为全执行的 **3.769207% / 1.497291%**；读、写两种raw计数分别求比完全一致。这是按数据量加权的条件体执行比例，不是“有多少CTA执行过一次”，也不是时间百分比。先前仅依赖logical-byte模型的4.550457% / 2.278541%已被固定策略实验推翻。详见 `lp_fa4_comparison/TMEM_FIXED_COUNTERS.md`。

## row_sum 的影响需要同时看周期和运行频率

仅把稳态64条FADD2、旧sum缩放FMUL、sum更新FADD改为NOP；保留首轮有限sum、所有非目标机器码和控制字段。每对固定相同的O策略。

| S | 固定O策略 | 保留row_sum，ms | 冻结row_sum，ms | 时延下降 |
|---:|---|---:|---:|---:|
| 170100 | 全跳过 | 247.744552 | 239.670512 | 3.26% |
| 170100 | 全执行 | 300.478781 | 287.700106 | 4.25% |
| 510300 | 全跳过 | 2440.858098 | 2491.211576 | −2.06% |
| 510300 | 全执行 | 2863.156360 | 2750.371653 | 3.94% |

冻结sum破坏最终归一化，不能作为精度正确的优化。它测量的是原排程中移除这些算术的效果，NOP仍保留原调度约束。

长shape、O全跳过的独立NCU对照提供了反向时延的解释：elapsed cycles减少3.0056%，TC active从60.31%升至62.18%；由cycles/duration折算的运行频率约从1482.058降至1412.928 MHz，抵消周期收益。MMA ops、MMA指令数、TMEM读写四项计数完全一致。NCU时长仅作诊断，不能替代上表NSYS性能；**这组row_sum实验当时没有采集clock reason**，不判断其频率变化的具体机制。后文新增的功耗限制观测属于另一组sourcecounter窗口，不能倒推至本组。详见 `lp_fa4_comparison/lp_rowsum_evidence_v1/RESULTS.md`。

## 当前资源预算说明什么

原生LP普通计数器：

| S | TC active | TMEM active | 归一elapsed cycles/双Q-KV步 | 归一TC active cycles/步 |
|---:|---:|---:|---:|---:|
| 170100 | 58.12% | 68.88% | 1761.953 | 1024.047 |
| 510300 | 59.26% | 70.43% | 1728.034 | 1024.033 |

归一化使用总logical工作量 `W=40*ceil(S/256)*ceil(S/128)` 和148个SM。每步实测16条tensor指令，16777216个FP8浮点操作；两shape的TC活跃周期都约1024。这个结果说明MMA实际活跃时间并非只有提交流水图上的几条短线。提交起止时间不能代表异步MMA执行时间。

TC与TMEM可重叠，不能相加成超过100%的“时间占比”。余下约704–738个归一elapsed周期也不能在尚无隔离证据时全部归给某一个等待或组件。

SMEM模型已计入MMA A/B和scale读取、GMEM→SMEM的TMA填充等。每步逻辑MMA/scale读102400 B，KV/SF填充33792 B。若假设128 B/cycle，读服务需求800cycles，填充为264个同带宽等效cycle；端口是否共享决定能否相加。128 B/cycle并非本机独立实测峰值，这些数不能直接称为实测SMEM瓶颈。源计数及边界见 `lp_fa4_comparison/MEMORY_RESULTS.md`。

## 流水证据的可信范围

第一版全角色探针在两shape引入约27.53% / 25.77%时延，出现局部内存读写和大量额外控制流。保留记录，但不以其百分比代表原kernel。

第二版只采softmax0、early/late各8步、每步5个时间点。实际导出机器码无新增LDL/STL，STACK0，静态指令仅增约3.95%；关闭探针的全部.text与原baseline相同。两shape都已完成off/on/on/off对照，按各组最小观测值，额外时延约1.90% / 0.45%。它仍是selected CTA、selected work tile、selected lane的局部样本，不是全grid平均；单角色图也不能独自证明另一个角色在每个区间做了什么。

实际图、原始时间戳、CSV保存在 `lp_timeline_probe_cpu_v2/figures/index.html`。局部每步平均如下，单位ns：

| S / 窗口 | S等待 | S就绪到P发布 | row_sum程序区间 | stats-empty等待 |
|---|---:|---:|---:|---:|
| 170100 / early | 72 | 624 | 156 | 692 |
| 170100 / late | 60 | 644 | 196 | 164 |
| 510300 / early | 72 | 648 | 148 | 732 |
| 510300 / late | 64 | 688 | 216 | 140 |

这些是包含探针的程序/等待跨度。stats-empty等待涉及双stage交叉释放：correction处理stage1后释放stage0的empty，处理stage0后释放stage1的empty；它不能等同某一stage的O算术耗时。原生O工作量低也不能证明这整条握手链已被隐藏。

### 匹配row_sum探针：局部计算减少后，等待补回了多少

两shape的`off_keep / probe_keep / probe_freeze / off_freeze`八批现已完成。新独立H40 S8193四臂门通过：keep与原始输出逐位相同且通过参考门，freeze有限且重复一致，两个sum模式各自off/probe逐位相同。freeze仍故意改变归一化，不是正确FA。计时点保持v2的五边界，66条算术仅改成保留原控制字段的NOP。

令R为P发布至sum边界的程序跨度，W为随后stats-empty等待，T=R+W。下表是本轮每窗8步的均值，单位ns；Δ为freeze−keep，不能与前表另一轮的原生样本逐项替换。

| S / 窗口 | keep R / W / T | freeze R / W / T | ΔR / ΔW / ΔT | 原probe监控状态 |
|---|---|---|---|---|
| 170100 / early | 152 / 676 / 828 | 124 / 684 / 808 | −28 / +8 / −20 | 两臂均未观察到外部活动 |
| 170100 / late | 188 / 156 / 344 | 156 / 176 / 332 | −32 / +20 / −12 | 两臂均未观察到外部活动 |
| 510300 / early | 124 / 636 / 760 | 136 / 740 / 876 | +12 / +104 / +116 | keep原UNKNOWN，freeze无已观察活动 |
| 510300 / late | 180 / 132 / 312 | 148 / 136 / 284 | −32 / +4 / −28 | keep原UNKNOWN，freeze无已观察活动 |

**短shape局部支持部分row_sum被等待掩盖**：late的R减少32ns，W补回20ns，T只减少12ns；early也出现较小的等待补偿。长shape early却是反方向变化，而且keep原监控为UNKNOWN，不能强行归因或推广成全局隐藏比例。即使后续对末尾监控空记录另加时间窗复核，原UNKNOWN也保持不变。

freeze后R仍有124–156ns，是因为NOP保留原排程/控制字段，区间也包含探针及其他程序开销；它不等于还在执行原row_sum算术。两个softmax组同时freeze，而只采softmax0，另一组推进也会影响W。每个probe buffer只对应该臂**最后一次launch**，不是自动对应2个样本中的最优时延；不同臂同位置比较也不是同一次执行的同步观测。

四张可独立查看的实际对照图见[两shape early/late图集](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_timeline_rowsum_cpu_v1/figures_v1/index.html)，其中[短shape late图](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_timeline_rowsum_cpu_v1/figures_v1/rowsum_s170100_late_pair0.png)直接展示R减少、W补回。完整主核样本、扰动和范围说明见[本轮解释](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_timeline_rowsum_cpu_v1/INTERPRETATION.md)，原始80时间戳、逐步差值和未改写监控标签见[机器可读分析](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_timeline_rowsum_cpu_v1/analysis_v1/analysis.json)。完整原始归档1661954B，SHA256为`d8ef867a591311d7cef300647f616fba2b04650181417cb983064240adc0a5ad`。

## 部分exp与P转换：两个shape均已实测

六组小shape数值稳定性门、六组实际加载机器码门、十二组长shape性能，以及固定O全跳过的六组普通counter均已完成。exp只安全移除128条稳态score EX2中的68条，不能冒充删除全部exp；P转换用32条MOV零和32条NOP代替64条F2FP，保留P写入。二者都会改变FA数学结果。

| S | 固定O策略 | keep，ms | exp68，ms | P转换替换，ms |
|---:|---|---:|---:|---:|
| 170100 | 全跳过 | 247.781450 | 240.728622 | 236.446233 |
| 170100 | 全执行 | 301.801457 | 293.873796 | 289.383542 |
| 510300 | 全跳过 | 2434.658732 | 2408.998001 | 2334.494111 |
| 510300 | 全执行 | 2853.388626 | 2785.388408 | 2751.612659 |

六份普通counter中，MMA operations、MMA instruction count和TMEM读写量都与同shape的keep完全一致。部分exp在两shape的elapsed cycles均下降约1.86%。P转换替换的cycles仅下降约1.35% / 1.41%，其较大的毫秒收益伴随平均运行频率提高；不能把全部时延差归给F2FP。

exp68仍保留原指令位置和stall/scoreboard。删掉的68条所对应stall字段和为每warp71，剩余60条score exp的stall字段和为164；这些字段和不是整核周期。原排程未重新优化，因此小收益不能证明全部exp隐藏。详见 `LP_SOFTMAX_COMPONENT_PERFORMANCE.md` 和 `LP_SOFTMAX_COMPONENT_GATES_AND_LIMITS.md`。

## 正确数学的 LD.RED 对照

仅禁用LD.RED的构造，保留SM103架构选择，复用原ordinary x32 load和软件max分支。127、129、257、8193四shape在相同量化输入下输出逐位相同，最大误差0；两版本REG128、STACK0。硬件版实际有4个LD.RED位置；软件版改为普通load并增加max树。两版不是只改四条机器指令，重编译会改变排程。

| S | LD.RED主核，ms | ordinary load＋软件max，ms | LD.RED时延下降 |
|---:|---:|---:|---:|
| 170100 | 251.296445 | 263.588680 | 4.6634% |
| 510300 | 2514.771487 | 2537.916831 | 0.9120% |

两组都预热10次、NSYS主核2样本取本批最小值。普通counter证实同shape的MMA ops、tensor指令、raw TMEM读和写完全相同，原生O条件体工作量也保持。短shape HW/SW elapsed cycles为421111149.72 / 446253292.89，长shape3714055110.81 / 3968845131.59；运行频率分别约1650.68 / 1669.47 MHz与1470.29 / 1537.44 MHz。LD.RED的周期收益与实际毫秒收益不能混为一谈，也不能直接用一次NCU诊断时长解释另一批NSYS的全部差异。

完整函数指令数由机器字解析得到4048→4112，包含NOP等无操作数指令；不能用smoke中的简化opcode正则总和代替。软件版多61条FMNMX3、2条FMNMX，4条普通LDTM替换4条LD.RED；MUFU.EX2、FP8转换、row_sum和MMA静态数量不变，另有少量IMAD/MOV/NOP排程差异。6份实际NCU报告的完整函数机器字和selected SASS均与对应导出物匹配。全部样本、完整指令差异及归档SHA见 [LD.RED对照结果](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_fa4_comparison/lp_sw32_runtime_evidence_v1/RESULTS.md)。

## wholeoneadd：双shape、双O策略已完成

这里比较的是两个匹配源码版本：`matched_sw32_native`保留完整软件max/softmax，`oneadd_keep_loads`保留同样的普通x32 score加载。首个masked KV仍执行原softmax并初始化有限sum/max；只有稳态改为每个score执行一次`S+1`后进入原FP8转换，冻结初始化sum/max，并发布`acc_scale=1`。原P写入、scale发布、fence和所有流水握手保留。因此它是整段稳态数学的组合诊断，既不是每warp只有一条add，也不是正确FA的优化。

4组小shape策略验证、4组实际加载身份、8组长shape性能和固定skip的4组普通counter均已完成。q8193下oneadd的skip/execute输出摘要相同；两个长shape中，各oneadd策略都与同进程未强制O策略的oneadd基线逐位相同。这个交叉检查验证了O乘1/跳过的一致性，不能当作FA golden通过。

每批仍预热10次、正式2次，以下仅列NSYS主kernel所测最小值。比较双方固定相同O策略，且都使用SW32 score/max路径作为构造起点；不能把这里的matched数字与另一批原生LD.RED基线混用。

| S | 固定O策略 | matched SW32，ms | oneadd keep loads，ms | 时延减少 |
|---:|---|---:|---:|---:|
| 170100 | 全跳过 | 261.445225 | 232.618932 | 11.026% |
| 170100 | 全执行 | 310.130823 | 255.921958 | 17.479% |
| 510300 | 全跳过 | 2577.300661 | 2414.211397 | 6.328% |
| 510300 | 全执行 | 2949.965718 | 2629.100599 | 10.877% |

独立逐元素二进制审计验证稳态每lane的128个当前迭代score：`4×LDTM.x32 → 128 scalar add → 64 FP8转换 → 4×STTM.x8`，每个元素恰好覆盖一次。两处等待在连续两轮的16种路径中都没有读取旧score。实际静态MUFU.EX2由257降至128、FADD2由127降至63；保留下来的主要是首KV原算法。两版都有48条静态UTCQMMA、8条普通LDTM.x32、128条FP8转换，实际launch均为grid148、block512、REG128、动态SMEM190464。这个源码重新编译实验会改变排程，不能称为原排程中只移走一条指令的成本。审计来源见 [实际数据流检查](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_oneadd_binary_audit_cpu_v1/ONEADD_ACTUAL_BINARY_DATAFLOW_REVIEW.md)。

### 固定skip的周期与实际工作量

以下来自四个独立NCU capture，不能替换上表NSYS性能。归一周期仍采用`平均SM cycles×148/W`；频率由同一次capture的cycles/duration推导。

| S | 版本 | 归一elapsed cycles/步 | TC active | 归一TMEM active cycles/步 | 推导MHz | NCU诊断ms |
|---:|---|---:|---:|---:|---:|---:|
| 170100 | matched SW32 | 1829.578 | 55.97% | 1223.805 | 1655.568 | 263.966496 |
| 170100 | oneadd keep loads | 1702.120 | 60.16% | 1216.846 | 1725.821 | 235.580512 |
| 510300 | matched SW32 | 1828.085 | 56.01% | 1223.720 | 1499.977 | 2618.673600 |
| 510300 | oneadd keep loads | 1695.795 | 60.38% | 1216.733 | 1499.064 | 2430.652064 |

oneadd的elapsed cycles分别减少6.9665% / 7.2365%。短shape还伴随较高的运行频率，长shape两次推导频率接近1500MHz；相应NCU诊断时延减少10.7536% / 7.1800%。这些是各自capture内的观察，不能用来精确拆解另一批NSYS的收益。

同shape的MMA ops、tensor指令数以及下面的raw TMEM读写，matched/oneadd均完全一致：

| S | FP8 MMA ops | tensor指令数 | raw TMEM LDT | raw TMEM STT |
|---:|---:|---:|---:|---:|
| 170100 | 593098073702400 | 565622400 | 18396134400 | 4807577600 |
| 510300 | 5335207032913920 | 5088049920 | 165401821440 | 43247786240 |

因此本对照没有通过删掉MMA或score读写量来获得这些周期变化，O策略也相同。TC活跃周期仍约1024/逻辑步，而TMEM活跃周期从约1224变为1217。**`1024/1222≈83.8%`只是此前活动观察的比例，不是Tensor Core利用率的硬上限**：TMEM active可以与别的活动重叠，排程变化也会改变该数，不能把它当作独占端口服务下界。当前证据尚不足以把剩余等待唯一归因于TMEM或某一个握手。

全部16个正式NSYS样本、动态计数、4个新O策略的精度/身份门及归档SHA见 [固定O的wholeoneadd结果](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_fa4_comparison/lp_source_guard_evidence_v1/RESULTS.md) 和 [机器可读汇总](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_fa4_comparison/lp_source_guard_evidence_v1/SUMMARY.json)。短批观察不等于充分重复的恒频因果结论。

## constant-P bypass：去掉稳态score通路后仍有较大剩余开销

本轮以`oneadd_keep_loads`为匹配母本。bypass源码将稳态score输入明确置零，编译器进一步把`0+1`与大部分FP8转换常量折叠。因此实际稳态指令为235→63条（包含回边），4个score `LDTM.x32`→0、128条scalar add→0、64条pack→1；它是**宽范围constant-P诊断，不是只删除score load**。首KV原路径保留，4个P stores、两处TRYWAIT、3个BAR.ARV、两处fence和P arrive保留。两臂都不再是正确FA。

新的4个smoke门、4个实际加载身份门、8个长shape性能批和4个固定skip普通counter全部完成。每个shape重新编译的完整cubin与各自审计母本一致，再只修改两个O guard谓词字节。四策略均与自己的source baseline逐位一致，skip/execute摘要也按parent相同；REG128、STACK0，正式launch仍为grid148、block512、动态SMEM190464。以下是本轮新配对数据，不能用前一轮keep数据替换。

| S | 固定O策略 | oneadd keep loads，ms | constant-P bypass，ms | 所测最小时延减少 |
|---:|---|---:|---:|---:|
| 170100 | 全跳过 | 232.929020 | 210.665871 | 9.558% |
| 170100 | 全执行 | 256.408364 | 216.400727 | 15.603% |
| 510300 | 全跳过 | 2387.012096 | 2138.782336 | 10.399% |
| 510300 | 全执行 | 2639.425542 | 2322.397894 | 12.011% |

仍为预热10次、正式2次，仅取NSYS主kernel设备时长。全部批次原监控eligible=true，表示整个进程采样中没有观察到其他GPU任务且配置稳定，不等于逐kernel恒频或证明独占。

固定skip普通counter给出更清楚的周期变化：

| S | 版本 | elapsed cycles/逻辑步 | TC active | TC active cycles/步 | TMEM active cycles/步 | 推导MHz |
|---:|---|---:|---:|---:|---:|---:|
| 170100 | keep loads | 1699.464 | 60.25% | 1023.927 | 1216.816 | 1712.261 |
| 170100 | constant-P | 1546.767 | 66.20% | 1023.959 | 1116.920 | 1745.995 |
| 510300 | keep loads | 1695.115 | 60.41% | 1024.019 | 1216.754 | 1496.405 |
| 510300 | constant-P | 1540.551 | 66.47% | 1024.005 | 1116.746 | 1510.873 |

归一方法仍为`平均SM cycles×148/W`。TC/TMEM active由仅保留两位小数的百分比乘算，是相应精度的估计值；显示的小数位不代表更高计数精度。elapsed cycles减少8.985% / 9.118%；NCU诊断时延减少10.744% / 9.988%，其中伴随运行频率变化。NCU与NSYS分别采集，不能把这些比例跨批次拼接为精确因果分解。

两shape的实际FP8 MMA ops与tensor指令数分别仍为593098073702400 / 565622400、5335207032913920 / 5088049920，keep与bypass精确相同。实际两个MMA没有通过减少动态工作量而获得收益。TMEM原始计数如下：

| S | keep raw LDT | bypass raw LDT | LDT减少 | 两臂相同的raw STT |
|---:|---:|---:|---:|---:|
| 170100 | 18396134400 | 309836800 | 98.3158% | 4807577600 |
| 510300 | 165401821440 | 2625061120 | 98.4129% | 43247786240 |

读取差分精确等于`512C(N−1)`，对应删除首KV以外的双Q score逻辑payload `131072C(N−1) B`。这里逻辑bytes/raw差分为256，是被删除**bulk x32 score**的差分证据，不能套到scalar x1 stats，也不是所有raw metric到物理字节的通用转换。共同stats在本差分中抵消。

**raw读取减少约98.4%，TMEM active归一周期却只减少约8.2%，TC active仅升到66.20% / 66.47%。** 这不支持把全部TMEM active视为score LDT的独占服务时间；剩余活动仍可能包含其他TMEM操作、MMA及流水交叠。constant-P还改变了add、pack、数据值和排程，因此不能由它单独断言score load成本，或唯一判断最终瓶颈。原先83.8%的活动比值也不是必须达到的目标。

完整16个主核样本、8份实际NCU函数核验、fresh-shape对象与计数差分见 [constant-P结果](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_fa4_comparison/lp_bypass_guard_evidence_v1/RESULTS.md) 和 [机器可读汇总](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_fa4_comparison/lp_bypass_guard_evidence_v1/SUMMARY.json)。完整小归档5062811 B，403个文件逐项SHA通过，另8个NSYS原报告留在远端并保留SHA；归档SHA256为`8f27fa233c3229d347d99d6e02760df72d56c560721aa10de64fa1ce1cbc80ac`。

## wholeoneadd内存工作量：TMA/MMA保留，HBM字节不能视为固定

wholeoneadd fixed-skip的两shape traffic/smem四组普通capture已完成独立核验：原始NCU重新导出CSV与SASS、完整函数机器字、当前shape所选host对象、原始指标/单位和监控分类均匹配。下表与已有原生LD.RED/native-O内存报告比较，双方不是所有因素严格匹配的因果对照。

| 保持完全相同的指标 | S170100 | S510300 |
|---|---:|---:|
| TMA executed / requests | 141832236 | 1273289676 |
| TMA global load bytes | 1195493376000 | 10748656680960 |
| TMA global store bytes | 3483648000 | 10450944000 |
| SMEM UTCCP wavefronts | 1131244800 | 10176099840 |
| SMEM MMA matrix A wavefronts | 9049958400 | 81408798720 |
| SMEM MMA matrix B / 1CTA wavefronts | 18099916800 | 162817597440 |

这表明量化输入TMA与MMA/scale相关SMEM工作量没有被整段softmax源码消融删掉。但LSU SMEM read wavefront两shape分别增加10.76% / 7.84%，write减少2.03% / 2.37%；不能声称全部SMEM计数相同，也不能把wavefront相加成互斥service cycles。

HBM流量并不固定：短shape从历史原生14.1669 GB变为16.2450 GB；长shape从1.744122 TB变为2.987815 TB，增加71.31%。长shape L2 sector hit rate由74.49%变为61.34%，L2 bytes从12.592378 TB变为13.380169 TB。TMA请求相同不等于实际HBM流量相同，缓存状态和调度会影响后者；这组历史对照不能把时延差全部归因于softmax算术。

oneadd这两次traffic捕获按同次DRAM bytes/time算为0.06855 / 1.22584 TB/s，属于NCU replay诊断速率，不替代NSYS性能，也不代表稳定峰值利用率。四组新capture原监控均eligible=true；历史原生短shape原UNKNOWN标签保持不变。详细原值、单位、限制和119文件归档见 [oneadd内存独立审查](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/LP_ONEADD_MEMORY_INDEPENDENT_REVIEW.md)；归档SHA256为`681d013eb552114fa31e08af3f1232ff283a98c291bf31aa243d60fd8f742e68`。这些是oneadd的内存证据，不能冒充尚未采集的constant-P memory captures。

## 稳态scale值通信：删除标量往返只释放不到1%的周期

在constant-P母本上，稳态`acc_scale`固定为1。新版本删除它的scalar TMEM store/load和专用fence，correction本地取1；保留全部stats-full/empty、P+O、Sready、score-drain及首尾/persistent交接。该版本仍是数学诊断，不能把正确FA中的动态scale直接替换为1。

127/129/257/8193四个H40 shape及两个大shape均与对应控制版本逐位一致。两个大shape每次重新导出的完整cubin与q8193审计版本相同；48条静态MMA、24条UTCCP、12条TMA load、4条TMA store、18条UTCBAR、8条P STTM.x8及全部named/sync指令数量保持。REG128、STACK0，无LDL/STL。编译器同时改变ballot形式和排程，所以这里测的是统计值通路，不是单条load延迟。

| S | 保留通信：本次合格样本最小ms | 本地scale=1：本次合格样本最小ms | 普通counter周期减少 | TC active前→后 |
|---:|---:|---:|---:|---|
| 170100 | 209.295435 | 207.896692 | 0.800% | 66.38% → 66.92% |
| 510300 | 2149.697300 | 2168.635024 | 0.862% | 66.42% → 66.99% |

每批预热10次、正式2次，只统计NSYS主kernel设备时长。长shape首次control批次观察到其他GPU任务，已保留并排除；重测的成对最小值为2149.697300/2179.185353ms。表中local-scale最小2168.635024ms来自另一批合格样本，因此不能将跨批次最小值差解释为精确因果。短shape的样本内波动也大于约0.67%的最小值差。没有观察到稳定的大幅时延收益。

四组普通counter均未观察到其他GPU进程，配置相同。实际MMA ops与tensor指令数保持；删除的scalar读、写raw差分均精确等于`8*C*(N−1)`，短282598400、长2543386880。处理版剩余raw LDT为27238400/81674240，raw STT为4524979200/40704399360，分别等于`1024*C`与`128*C*N`。这验证了标量通路确实消失、P写入量保留；raw单位仍不能无条件换成物理字节。

归一elapsed周期为1542.642→1530.298、1541.793→1528.504，TC活跃仍约1024周期/逻辑步。运行频率在对应NCU捕获中也下降，不能把这些频率跨批次用于精确解释NSYS最优时延。该标量值通路无法解释剩余约三分之一的非TC活跃时间；同步本身的影响仍须单独隔离。

完整20批记录、异常批次、实际加载身份及机器码核验见[scale值通信结果](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_stats_value_cpu_v1/RESULTS.md)。归档包含439个文件，6个NSYS原报告留在远端并记录SHA；归档SHA256为`8a70ceac086bdca3164897897293ff27486f203bfba263d582faefb076cca04d`。

随后已完成只省去**内部稳态**stats-empty等待的GPU实验，保留first/last、所有release和phase翻转，结果见下一节。最初的30组抽象DAG检查只是设计辅助，不作为CUDA同步合法性的完整证明。详见[内部等待设计](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_stats_value_cpu_v1/NEXT_INTERIOR_WAIT_DESIGN.md)。

## 内部stats-empty等待：跳过后没有释放周期预算

两臂使用同一constant-P + local scale=1 + O全跳过母本，仅让内部steady的stats-empty acquire在最后一步执行。首步、末步、所有release、phase翻转、每轮Sready、P/O和persistent交接保留。该诊断不能直接替代正确FA。

| Shape | 保留内部等待，最小ms | 跳过内部等待，最小ms | 最小时延变化 | elapsed周期变化 | TC active前→后 |
|---|---:|---:|---:|---:|---|
| (1,40,170100,128) | 208.337097 | 209.075614 | 增加0.354% | 增加0.832% | 66.85% → 66.30% |
| (1,40,510300,128) | 2165.262927 | 2144.957457 | 减少0.938% | 增加0.710% | 66.98% → 66.51% |

预热10次、正式2次，仅用NSYS主kernel时长，四组性能和四组普通counter原监控均eligible=true。全部时延样本分别为：短control 208.337097/216.138204、短skip 209.075614/216.799668；长control 2165.262927/2186.652486、长skip 2144.957457/2168.094471 ms。两个样本不能建立微小差值的统计显著性。

普通counter的归一elapsed周期为1531.679→1544.419、1528.858→1539.716。长shape同次NCU推导频率从1489.584升到1514.653 MHz，周期略增而设备时间略减，显示小幅时间收益不能当作等待消除的净收益；这些频率不能精确套到另一批NSYS最小值。短shape同次推导频率为1734.874→1740.828 MHz。

两shape实际FP8 MMA ops及tensor指令数逐一相同；raw TMEM读取仍为27238400/81674240（1024C），写入仍为4524979200/40704399360（128CN）。因此没有靠减少MMA或P写入得到结果。从源语义计数，每个softmax角色分别省去了35298200/317843600次内部acquire；这不是实际轮询指令数。

4个非对齐长度127/129/257/8193、3个seed、两臂各20次重复共24个worker，另补8065（N=64、1280个double-Q tile）相同seed和重复次数共6个worker，全部有限、重复逐位一致、对照逐位一致。8065与8193覆盖persistent下偶数/奇数N相位并使用相同完整cubin；两个大shape也在当前量化输入上直接调用控制AOT对照。该一致性只对诊断版本成立，不是正确FA golden验证。

实际机器码确认中间迭代确实绕过stats-empty wait，Sready、首尾等待、phase翻转均保留。48条MMA、24条UTCCP、12条TMA load、4条TMA store、8条P STTM.x8及所有同步指令静态数量相同；无LDL/STL，REG128、STACK0。编译器调整了寄存器和排程并净增8条静态指令，因此这是依赖消融，不是单条wait的延迟测量。identity_control观察到外部任务，仅用其完整机器码身份，不采用时延。

**这条内部等待在当前constant-P诊断流水中不是剩余约三分之一非TC时间的主要来源。** 大量等待跳过后周期不降，支持其大部分成本被其他推进依赖覆盖；分支与编译排程影响微小差值，不能断言原等待成本严格为零。下一步要区分P/S TMEM别名造成的score-ready/score-drain依赖、MMA/UTCCP和TMA/SMEM重叠；这些保护不能无条件删除。

完整数据见[内部等待消融结果](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_stats_wait_cpu_v1/RESULTS.md)，含两个shape全部样本和实际加载代码核验。归档634个文件、9280887 B，另4个NSYS原报告留在远端并保留SHA；归档SHA256为`42dcc49605cbce862e15c8321054700dcdbaea2097efc0b635588674800f8cb1`。

## constant-P自身的内存证据：输入及MMA/scale搬运仍完整

补齐了constant-P + local scale=1 + Oskip自身的双shape traffic/smem捕获，使用内部等待实验control的同一完整cubin。没有修改kernel或插入计时指令。仍为10次预热，NCU选1次kernel、traffic 3 passes/smem 4 passes；这些时长只用于同次诊断速率，不能替代前面的NSYS性能。

| S | HBM总GB | 同次HBM平均GB/s | L2总TB | L2命中率 | TMA读取TB |
|---:|---:|---:|---:|---:|---:|
| 170100 | 11.398306 | 54.028 | 1.207577 | 98.02% | 1.195493 |
| 510300 | 2958.875741 | 1342.792 | 13.608041 | 62.68% | 10.748657 |

两shape的TMA读取仍精确满足Q/K/V payload加1/32 scale的模型，TMA指令/请求仍为141832236/1273289676，与历史原生和oneadd对应值相同。TMA store raw仍为3483648000/10450944000 B，即逻辑BF16 O的2倍，差异尚未解释。数据说明TMA工作保持，而L2/HBM实际流量会变化，不能把不同版本的HBM流量假设成同一数值。

| S | LSU read wavefront | LSU write wavefront | UTCCP wavefront | MMA A wavefront | MMA B 1CTA wavefront |
|---:|---:|---:|---:|---:|---:|
| 170100 | 668362 | 22064027 | 1131244800 | 9049958400 | 18099916800 |
| 510300 | 2422079 | 65800246 | 10176099840 | 81408798720 | 162817597440 |

每逻辑双Q/KV步仍为UTCCP=32、MMA A=256、MMA B=512个raw wavefront，独立布局对应102400 B的MMA/scale SMEM读取；TMA KV/scale填充33792 B/步，另有Q、epilogue及LSU摊销。沿用128 B/cycle模型假设，读侧800 cycles、填充264个128 B份额；这不是本机实测峰值或可直接相加的实际耗时。读写端口及流水重叠仍需单独实验。

三组捕获原eligible=true；短SMEM采用gap3，原eligible=false/UNKNOWN保持。补充审查证明唯一缺表头的pmon查询开始于worker完成全部GPU工作并写出结果至少1.678814秒后，晚于保守完成上界加1秒padding，采集前到完成的监测没有外部活动。首个短SMEM批次实际观察到tensor_freq活动，保留并排除；其他UNKNOWN也未修改原标签。没有暂停外部实验或改clock/power。

这些数据确认当前简化内核没有删掉输入TMA及MMA/scale的SMEM工作，但还不能唯一确定剩余非TC时间归属。随后完成了score-drain通知的独立实验：保留QK完成保护，配对省去没有score reader的稳态通知，首KV与跨persistent边界保持，结果如下。

完整记录见[constant-P内存结果](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_constantp_memory_v1/RESULTS.md)。135个文件已归档并逐项SHA核验，归档1943351 B，SHA256为`239b9a5cc55d76f26bb97dfc8ec1b65aa71378bf193c38eafa44be65de1c8828`。

## score-drain通知：只暴露约1%的周期成本

母本仍为constant-P + local scale=1 + O全跳过，保留原stats-empty和MMA自身S-full等待。处理版仅省去内部score-drain的配对arrive/wait，保留第一步真实score读取及跨persistent的尾部通知。两臂都是数学诊断，不是正确FA。

| Shape | 保留通知最小ms | 省去通知最小ms | 最小时延减少 | elapsed周期减少 | TC active前→后 |
|---|---:|---:|---:|---:|---|
| (1,40,170100,128) | 206.978320 | 205.848747 | 0.546% | 1.208% | 66.72% → 67.54% |
| (1,40,510300,128) | 2157.556668 | 2070.800402 | 4.021% | 0.963% | 67.01% → 67.66% |

每批10次预热、2次正式调用，仅取NSYS主kernel设备时长。归一elapsed cycles/逻辑步分别1534.788→1516.251、1528.163→1513.442。同次NCU推导频率短1739.191→1728.730MHz、长1495.230→1561.440MHz；NCU与NSYS为不同捕获，不能拿这些频率精确修正NSYS最小值，也不能把长shape的4%时延差全部归为通知收益。两个样本的小差值不代表统计显著。

两shape实际MMA运算数、tensor指令数逐项相同；raw TMEM读仍为27238400/81674240，写仍为4524979200/40704399360。48条静态MMA、24条UTCCP、12条TMA load、4条TMA store、8条P STTM.x8及全部SYNCS/FENCE数量保持；REG128、STACK0、LOCAL0，无LDL/STL。编译器改变了部分寄存器分配和调度字段，所以这是源代码依赖消融，不能称为仅改barrier机器字。

H40长度127/129/257/8065/8193、三个seed、两臂共30个worker，各20次重复均有限、逐位稳定且与同输入control逐位一致；两个大shape也验证同输入control输出与实际加载完整机器码。host-only CuTe布局编译确认SFA/SFB分别4列，与实际UTCCP地址一致；保留QK完成等待提供的存储复用保护。

10个正式批次中4个原监控通过，6个原UNKNOWN的唯一异常是pmon省略空行表头。补充审查只接受与同次run有表头空行严格一致的GPU0加11个“-”、返回码0、无stderr、无PID且同次compute-app快照无foreign PID；仍审查完整原进程窗口和1秒padding。原始eligible及telemetry未改，补充采用状态单独保存。采样不构成绝对独占证明。

这条通知与前述内部stats-empty都没有释放大块周期预算，剩余约三分之一非TC时间不能主要归于它们。下一步回到保留完整score-drain的control，仅检查MMA在稳态QK0后立即等待S-full是否妨碍独立PV1准备与提交；不把两种等待同时删除。

全部样本、同步边界和审查见[score-drain结果](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_score_drain_cpu_v1/RESULTS.md)。640个文件本地逐项SHA验证通过，归档9073212 B，SHA256为`90ead74e36f372e097974d9625b10cc610b789a8e988533344e734ab5eeb6ae3`，另4个NSYS原报告留在远端并记录SHA。

## QK0完成等待后移：周期下降12.35% / 12.43%，TC活跃升至约76.4%

这次发现了比前两项通知删除明显得多的收益。回到保留完整score-drain和stats的constant-P/local-scale/Oskip控制版，仅把稳态QK0的完成等待放到PV1提交之后、QK1准备之前。没有删除等待；每轮两次S-full观察和全部commit、phase、named通知均保留。QK0与PV1数据/scale地址不相交，后续可能冲突的QK1前仍显式等待QK0完成。

| Shape | 原位置最小ms | 后移最小ms | 时延减少 | elapsed cycles/步 前→后 | 周期减少 | TC active 前→后 |
|---|---:|---:|---:|---|---:|---|
| (1,40,170100,128) | 206.290912 | 193.055537 | 6.416% | 1530.549 → 1341.544 | 12.349% | 66.90% → 76.33% |
| (1,40,510300,128) | 2148.305245 | 2009.788957 | 6.448% | 1529.747 → 1339.557 | 12.433% | 66.94% → 76.44% |

两种长度的实际MMA ops、tensor指令数、raw TMEM读写完全相同。每步TC实际活动仍约1024周期，而elapsed减少189.005/190.190周期。**即使稳态softmax已简化且O算术全跳过，MMA角色的等待放置仍会限制流水推进。** 原来在QK0后立即等待，阻止了独立PV1的准备与提交；后移这道等待释放了可重叠空间。这支持存在明显调度空隙，不能把全部残余时间直接归给SMEM/HBM带宽。

同次NCU推导运行频率从1735.974→1635.916MHz、1495.854→1398.790MHz；这组收益不是升频造成。NCU与NSYS是独立捕获，不能把频率跨批次精确修正NSYS；只有两个性能样本，也不能断言6.4%是稳定长期均值。四组普通counter原监控全部通过；10个正式批次另有4个仅缺pmon空行表头，通过同次空数据行严格匹配复核，原标签保持。

完整NSYS样本：短control 206.290912/216.577218、短后移193.055537/202.568881；长control 2148.305245/2175.964381、长后移2014.536243/2009.788957ms。每批预热10次、正式2次，不计host循环、初始化和等待。

只修改mma函数，非目标调用AST多重集保持。反汇编确认control的QK0等待在PV1之前，处理版四条PV1 MMA之后才执行该等待，再进入QK1。所有MMA/UTCCP/TMA/P写入/SYNCS/BAR/FENCE与浮点算术静态数量保持；REG128、STACK0、LOCAL0，无LDL/STL。MOV.SPILL/R2UR.FILL各从2增到4，还有少量寄存器和排程调整，因此这是源代码等待放置实验，不是某条wait的纯延迟。

五个H40非对齐长度127/129/257/8065/8193、三个seed、两臂共30个worker各20次重复全部有限、逐位稳定、与同输入control逐位一致；两个大shape重新编译的完整cubin和NCU实际加载函数也逐一核验。**两臂仍是数学诊断，193.06/2009.79ms不能作为正确FA成绩。** 相同改动在完整softmax下的独立实验随后完成，未复现收益，见下一节；也不能把本轮改善与score-drain删除的收益直接相加。

实测计数图见[周期与TC活跃比例](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_mma_wait_figures_v1/cycles_and_tc.png)。另有[已核对的程序顺序示意](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_mma_wait_figures_v1/verified_program_order.png)，后者是等宽顺序图，不是实测时间线。完整证据见[QK0等待放置结果](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_mma_wait_cpu_v1/RESULTS.md)；641文件本地逐项SHA通过，归档9077883B，SHA256为`dbc2d6b8835a1e84886b69ad969f30c9c731ca9668746174ee6065754a9758f4`，4个NSYS原报告留远端并保留SHA。

本节归档时的后续设计见[后续实验](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_mma_wait_cpu_v1/NEXT_STEPS.md)。其中完整FA分支现已完成；QK1的对称等待跨迭代后移和固定MMA工作的SMEM/scale/TMA供给微基准仍未运行。

## 完整FA对照：QK0等待后移未复现诊断版收益

独立恢复正确LD.RED控制源，保留完整row_max、exp、row_sum、P量化和原生动态O correction，仅应用同一QK0等待位置修改。控制完整cubin为`1fa1d5c2e94186237a40fe87f438dc0cc5d409871be87ed132bc046ec3ef4145`，处理版为`66d3b48cac011c2c6f017989c4bd41ddde199443a84dd673b0e138e8142d5da9`。未修改上游生产代码。

| Shape | 完整FA原位置 ms | 完整FA后移 ms | 最小时延变化 | elapsed周期变化 | TC active 前→后 |
|---|---:|---:|---:|---:|---|
| (1,40,170100,128) | 251.649335 | 253.674257 | 增加0.805% | 增加1.337% | 58.00% → 57.23% |
| (1,40,510300,128) | 2513.468365 | 2564.759852 | 增加2.041% | 增加1.795% | 59.26% → 58.22% |

每批10次预热、2次正式NSYS主kernel设备时长。全部样本：短control 251.649335/266.319993，短后移253.674257/267.524882；长control 2513.468365/2528.141029，长后移2564.759852/2592.571697ms。有效dense FA吞吐按4×40×S²×128计算，分别2354.739→2335.943 TFLOPS、2121.816→2079.382 TFLOPS，不把padding额外运算算入有效吞吐。

普通counter的归一elapsed周期为1765.624→1789.233、1727.873→1758.893。同次推导运行频率为1638.033→1681.787MHz、1455.589→1448.487MHz。两shape实际MMA ops、tensor指令数完全相同；raw TMEM读保持19077844416/167839062848，写保持5489287616/45685027648。这项差异不是通过改变O条件体工作量、减少score读/P写或MMA得到的。

与上一节并列，同样的等待后移在constant-P诊断中让周期减少12.35%/12.43%，在完整FA中却增加1.34%/1.80%。**因此诊断版暴露的MMA提交空隙，不能直接当成完整FA的可获收益。** 本轮没有观察到完整FA加速；原完成等待的暴露成本可能被P/O就绪等其他依赖覆盖，重编译的排程和寄存器变化也可能影响小幅退化。尚未采集匹配的MMA角色等待时间，不能把这解释成已精确测出某道P1等待的隐藏比例，也不能只凭两次样本断言稳定退化幅度。

五个非对齐H40长度127/129/257/8065/8193、seed0/1/13、两臂共30个worker，各20次重复均有限、逐位稳定且同输入control逐位相同。每个小shape重新计算原BF16输入的分块FP32参考，两臂质量指标完全一致：cosine 0.99853575–0.99870700，SQNR25.3362–25.8747dB，相对L2 0.0508468–0.0540988，max_abs 0.00966647–0.12032437。沿用LP-FA4质量门，并非严格max_abs容差；两个大shape用同输入原生control逐位对照和完整cubin身份核验，没有运行超大FP32 golden。

source只改变mma函数。反汇编保留48条MMA、4条LD.RED、全部exp/row_sum/转换、数据搬运及同步静态数量；REG128、STACK0、LOCAL0，无LDL/STL。MOV.SPILL/R2UR.FILL各从2增到4，并有少量整数和寄存器排程变化。QK0等待从0x4570移到PV1提交后的0x4890，QK1等待仍保留。静态数量及动态工作量是分别核对的证据，不声称二进制只移动一个机器字。

正式10批中5批原监控通过，5批仅缺pmon空数据行表头，通过同次严格空行匹配补充审查；所有原始标签保持。最初一次无空闲窗口在GPU worker启动前超时，原始记录存于no_launch_attempts，未计入性能。未操作其他进程或clock/power，采样仍不代表绝对独占。

完整结果及逐shape逐seed误差见[完整FA等待实验](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_native_wait_cpu_v1/RESULTS.md)。647文件本地逐项SHA验证通过，归档9621864B，SHA256为`0b1052461f1c52e193128fbe6a620315f687f60f6bb6a84b8545d15c74f788c1`，4份NSYS原报告留远端并保存SHA。当前生产候选仍保留原等待位置。

[诊断版与完整FA的周期变化对照图](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_native_wait_figures_v1/diagnostic_vs_native_cycles.png)直接展示收益没有迁移。随后已完成四个母本的MMA warp lane0六边界匹配探针，双shape实测见下一节。

## MMA角色实测：等待消失后转移到了其他就绪条件

四个母本各自off/on/on/off、两shape，共32批正式捕获；每批预热10次、正式2次，仅记录NSYS主kernel设备时长。每个on在相同输入上与off逐位一致；关闭探针的完整函数机器码与各自母本相同。12个H40小shape worker（127/8065/8193×4母本）各20次重复及native分块FP32质量门通过。实际大shape机器码的48条MMA、score/P数据操作和同步等数量保持，REG128/STACK0/LOCAL0，无LDL/STL；6个timer边界逐个与目标SASS同步和MMA位置核对。新增两条MUFU.RCP属于整数索引转换链，其他排程差异保留在审计文件。

本次匹配批次的关闭探针最优值如下；不是历史所有批次的最优值，也不与此前普通NCU跨批次计算精确频率校正。

| Shape | 完整FA原等待 ms | 完整FA后移 ms | constant-P原等待 ms | constant-P后移 ms |
|---|---:|---:|---:|---:|
| (1,40,170100,128) | 252.868874 | 254.001499 | 208.668526 | 193.692960 |
| (1,40,510300,128) | 2512.226325 | 2590.044364 | 2162.204637 | 2023.238304 |

完整FA的整体探针时延变化范围−0.232%至+1.316%，constant-P为+0.718%至+3.290%。后者是改变数学的诊断，不能当作正确FA成绩。整体扰动小也不能证明所采局部步具有同样小的扰动，timer/store会改变局部竞争；以下只作为匹配采样下等待转移的方向性证据。

采样选择CTA0首个work tile、MMA warp12 lane0。每个early/late窗口记录8个步骤，取7个完整A→下个A区间，汇总两次on捕获的14个局部步。所有数值是同一线程的程序跨度，不是异步Tensor Core执行时间，也不是全grid组件占比。

| S / 窗口 | 原位置QK0等待 A→B ns | P1/O1就绪 B→C ns | 循环另一侧 F→下A ns | 整步 ns |
|---|---|---|---|---|
| 170100 early | 166.9→27.4 | 315.4→461.7 | 651.4→646.9 | 1604.6→1604.6 |
| 170100 late | 160.0→13.7 | 98.3→98.3 | 386.3→569.1 | 1044.6→1088.0 |
| 510300 early | 169.1→27.4 | 336.0→516.6 | 697.1→710.9 | 1686.9→1776.0 |
| 510300 late | 162.3→20.6 | 125.7→274.3 | 425.1→436.6 | 1158.9→1202.3 |

短shape early的QK0等待减少139.4ns，P1/O1等待却增加146.3ns，整步平均不变；长shape late也是QK0等待减少141.7ns、P1/O1等待增加148.6ns。短shape late主要在PV0/QK0侧增加跨度。**原等待的位置有明显时间，并不意味着它全部处于关键路径的可消除部分。** B→C仍是P发布与O校正的联合条件，当前不能把它全部归给exp、O correction或某条存储指令。

图和原始数据见[完整采样报告](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_mma_probe_cpu_v3/RESULTS.md)、[双shape分段汇总](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_mma_probe_cpu_v3/figures/wait_transfer_measured.png)、[170100程序时间线](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_mma_probe_cpu_v3/figures/mma_timeline_170100.png)和[510300程序时间线](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_mma_probe_cpu_v3/figures/mma_timeline_510300.png)。每行时间线来自不同launch且单独归零，不是同次跨warp重叠采集；buffer属于第二次launch，不擅自绑定最优时延。44批记录全部通过原监控或严格空行schema复核；未操作其他进程或clock/power。

本轮1102个归档文件已在本地逐项验证SHA，归档13921368B，SHA256为`557b4417fbbb56128100949f11b46fd52f67ad8c6eee08657a3e0f859a1f84a0`；32份NSYS原报告留在远端并保存SHA。本地与远端生成的四套源码逐文件一致，三张PNG及三张SVG已完成视觉检查。

下一项转到[1CTA供给上限实验](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_1cta_supply_cpu_v1/DESIGN.md)：先匹配SS/TS的M128/N128/K128与scale布局，再加入SF复制和TMA。该项已完成预驻留MMA、SF刷新、目的地址对照和TMA输入/复用对照，见下节及新TMA报告。旧2SM微基准不能直接充当LP-FA4的单CTA上限。

## 单CTA供给校准：scale复制与消费关系有不同影响

新建独立1CTA MXFP8 M128/N128/K128基准，匹配SS（SMEM A/B）与TS（TMEM A、SMEM B）。两条预驻留路径的连续服务斜率都约256 cycles/K128，折合16384 FP8 ops/SM-cycle；四组对应LP每逻辑步约1024 cycles的实测TC活动预算。grid1/148、最小/190464B动态SMEM的结果一致。每组都等待的SS/TS成本约633/603 cycles，连续提交可以摊薄固定提交与完成开销。

在同一函数机器码内加入每组两次4x32dp128bit SF复制，然后保持相同流量只改为scratch目的地址，得到以下大批量斜率：

| 输入路径 | 常驻SF cycles/K128 | 复制到scratch | 复制到live SF |
|---|---:|---:|---:|
| SS：SMEM A/B | 256.000 | 271.999 | 284.000 |
| TS：TMEM A、SMEM B | 256.000 | 256.000 | 256.000 |

SS有约16 cycles的复制路径增量，加上live目的地址/消费关系相关约12 cycles；尚未独立排除地址映射影响，不能把后者当作纯RAW延迟，也不能将前者直接叫作SMEM带宽耗时。TS的持续斜率不变，但live/scratch每批固定项仍增加约92/82 cycles，小批次并非零成本。这不是完整FA的新时延，更不能将独立SS/TS成本不加验证地相加到整步。

三阶段全部非均匀输入、不同scale和交替SF正确性门通过，scratch最终word也在计时外完整检查。总计768条smoke、1152条正式矩阵记录，每配置预热10次、正式2次；原监控全部通过。clock64包括提交循环及最终完成等待，取每个launch最慢CTA区间后再取两次最小值，保留全部样本。全计时控制流包含函数尾部的慢等待分支；无local spill。

动态counter每臂MMA指令303104、FP8 ops317827579904。SS的MMA A/B各9699328个SMEM wavefront，TS A为0、B为9699328；复制臂均新增606208个UTCCP wavefront，live/scratch相同。实际加载函数字节逐项匹配；短counter的UNKNOWN仍保留，只用于工作量核验。未控制其他进程或clock/power。

详细数据、实测曲线和局限见[供给实验汇总](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/SUPPLY_FINDINGS_20261202.md)。下一步设计见[TMA供给对照](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/NEXT_TMA_SUPPLY_DESIGN.md)。当前只能说明SF发布有可见成本且SS/TS重叠不同，尚不足以唯一指定完整LP剩余瓶颈为SMEM、TMEM或HBM。

## 完整 score exp 删除：周期收益约4.4%/10.5%，长shape还受运行频率影响

新增两套独立源级对照，保留最新 LD.RED、row_sum、P 转换、O rescale 和所有搬运/同步。exp→max(x,1) 没有明显收益；但输入直通版实际只减少256条静态score EX2（prologue及稳态各128），其他opcode数量完全相同，因而揭示替代max掩盖了部分收益。以下是直通版的新配对批次，不与历史最优混用。

| Shape | 固定O | 原exp ms | 删除score exp ms | 时延减少 | elapsed cycles/步 前→后 | 周期减少 | TC active 前→后 |
|---|---|---:|---:|---:|---|---:|---|
| (1,40,170100,128) | skip | 248.828517 | 233.767093 | 6.053% | 1701.081 → 1624.547 | 4.499% | 60.20% → 63.03% |
| (1,40,170100,128) | execute | 299.956514 | 273.495628 | 8.822% | 2258.679 → 2026.867 | 10.263% | 45.34% → 50.52% |
| (1,40,510300,128) | skip | 2439.872323 | 2504.442668 | -2.646% | 1698.862 → 1623.856 | 4.415% | 60.28% → 63.06% |
| (1,40,510300,128) | execute | 2860.824264 | 2754.337492 | 3.722% | 2261.707 → 2024.653 | 10.481% | 45.28% → 50.58% |

每批预热10次、正式2次，表中为NSYS主kernel设备时长最小值，保留所有样本。短shape Oskip/execute周期分别减少4.50%/10.26%，长shape为4.42%/10.48%。这证实完整score exp仍有可见成本，也表明它不是全部残余周期的来源。O全跳过时删除exp后TC active仍约63%，不能直接达到满负荷。

长shape Oskip的NSYS最小时延反而增加2.65%；独立普通NCU中，周期下降4.42%，运行频率却从1482.95降到1380.04MHz（约−6.94%），频率下降超过周期收益。NCU与NSYS不是同次捕获，不能跨批次用该MHz精确修正最小样本。本轮额外只读386点观测中，101点落在长shape四个NCU profiler/replay包络，97点报告sw_power_cap Active；其余285点不用于捕获窗口机制结论。这是本轮包络的直接功耗限制证据，不是先前NSYS单次launch的精确归因。

完整函数4048→3792条，仅MUFU.EX2 257→1；剩余1条是local_scale。REG128/STACK0/LOCAL0，无LDL/STL。softmax及其等待辅助段以外2889条机器指令字节相同，72条相对跳转/调用/返回只因代码缩短发生地址重定位；规范化后语义序列和调度控制字段相同。softmax内部重新排程和寄存器分配仍有变化，不能称为固定原排程删除。每组实际加载函数、MMA ops/tensor指令/raw TMEM读写核对通过；两处固定O guard仅改两个字节。

两套实验各12个smoke、4个identity、8个perf、8个counter，共64个worker；每个smoke20次重复，原生control分块FP32质量门通过。直通版明确不是正确FA：掩码−inf可进入row_sum并令最终输出归零，但实际row_sum/P/PV等工作由机器码和动态计数独立证明仍在。不能将删除版成绩当成正确推理性能。两套各32批均通过原监控或严格空行schema复核，原始标签不修改。

[完整exp删除报告](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_full_score_mov_cpu_v1/RESULTS.md)、[双shape图](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_full_score_mov_cpu_v1/figures/full_score_exp_comparison.png)、[exp→max对照](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_full_score_exp_cpu_v1/RESULTS.md)、[本轮clock reason](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_full_score_mov_cpu_v1/clock_reason_observation_v1/RESULTS.md)。

## clock reason：仅在这一次sourcecounter窗口看到软件功耗限制

新增只读观测覆盖2026-12-02 **00:52:07.506–00:54:07.507（UTC+8）**，每0.5秒采样一次，共240次有效查询。其中只有样本0–11、共12次，对应`oneadd_keep_loads / skip / S510300`的worker状态`CAPTURE_PENDING`：GPU利用率均为100%，NVIDIA返回的`sw_power_cap`均为`Active`，active mask均为`0x4`。

这12次点样本的实际SM频率为1410–1695MHz，MEM为3996MHz，功耗1033.24–1094.29W，温度55–58°C。graphics应用/默认配置均为2032MHz，memory应用/默认配置均为3996MHz；requested/enforced/default/max功耗上限均为1100W，整段采样配置保持不变。温度限制、hardware slowdown、power brake、sync boost等其他记录的限制原因在这12点均未激活。

这提供了**该捕获包络内发生软件功耗限制事件的直接证据**，无需只凭功耗数值猜测。但`CAPTURE_PENDING`覆盖profiler/replay包络，不能精确归属于所选单次NCU kernel，也不能量化它贡献了多少时延。样本12–15已是`CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT`；样本16–239没有记录到运行中的sourcecounter，均排除出该机制结论。稍后的单次GPU进程快照为空也不能倒推整个窗口独占。该证据不能解释更早的row_sum、exp/P转换或LD.RED批次，也不能声称所有实验都受同一种功耗限制。

原始240行JSONL的SHA256为`01d81afb9e2c301c8fc22363d8e7fe528262570615c1785a1a412fc8c9b4e1c9`；原始字段及逐状态分类见 [clock reason观测审查](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/clock_reason_sourcecounter_observation_v1/CLOCK_REASON_OBSERVATION_REVIEW.md) 和 [原始采样](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/clock_reason_sourcecounter_observation_v1/samples.jsonl)。本次采样没有修改clock或power设置。

## TMA输入与双次复用：高L2命中时搬运可以被覆盖

补充四套独立供数对照，保留最初SF布局及runtime内层循环带来额外成本的结果。最终展开循环、四stage、B复用两次时，SS的常驻/TMA pool1为325.001/325.000 cycles/K128 MMA组，TS为255.999/256.001；pool256仍需385.064/372.326。两个runtime模式共用机器码，18组计数器证明MMA/SF翻倍而TMA字节不变。不能将这些微基准周期当完整FA时延，也不能把SS的325 cycles当硬件下限。

四套共1152条smoke、2160条矩阵正式记录和49组NCU捕获，预热10次、正式2次，逐元素精确验证，保存所有原始样本。详细结果与测量边界见[TMA供数与复用报告](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/TMA_SUPPLY_FINDINGS_20261202.md)。高缓存命中下TMA可覆盖这一结果，排除了“所有残余空闲必然来自GMEM→SMEM”的简单解释；没有证明完整FA的TMA总是被覆盖。

## 保留ADD/pack的score读取路径：O策略决定收益方向

新增共用函数、仅一个mode常量字节不同的重载/寄存器驻留对照。两臂都保留128 ADD、64 pack、全部P store/MMA/协议，并分别强制O全跳过和全执行。最初176寄存器版有local spill，拒绝进入正式对比；新共同配置softmax192、correction64、other64，STACK0/LOCAL0。

| Shape | 固定O | 重载 ms | 驻留 ms | 时延减少 | elapsed cycles/步 前→后 | 周期减少 |
|---|---|---:|---:|---:|---|---:|
| (1,40,170100,128) | skip | 232.558427 | 237.152956 | -1.976% | 1619.294 → 1710.509 | -5.633% |
| (1,40,170100,128) | execute | 282.021716 | 255.347343 | 9.458% | 2140.026 → 1893.609 | 11.515% |
| (1,40,510300,128) | skip | 2318.907862 | 2520.790720 | -8.706% | 1617.681 → 1707.720 | -5.566% |
| (1,40,510300,128) | execute | 2673.544794 | 2449.071984 | 8.396% | 2141.503 → 1895.120 | 11.505% |

预热10、正式2，主kernel设备时长取最小值；NCU周期来自独立捕获。skip周期也增加，因而不能把减速全部归给降频。execute组TC active由约47.8%升至54.0%；skip则由约63.3%降至59.9%。MMA工作、P写入和固定O工作量一致，score读差分精确匹配预期。

这是score读取路径删除，并非纯四条LDTM延迟：还绕过4条地址指令和54条寄存器搬运，驻留又引入跨迭代ADD依赖与不同数值。由此可证少读TMEM不必然加速，O工作与读取路径有明显非加性；不能单凭本实验宣布TMEM是或不是最终瓶颈。两臂都不是正确FA，不能拿其时延当生产性能。

全部128个值的初始化/每轮更新、32种慢等待路径以及mode值的1,838个CFG状态已审核；8个小shape重复worker、4个身份捕获、8个性能捕获、8个counter均保留。详细[对照报告](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_score_register_common_v1/RESULTS.md)、[解释边界](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_score_register_common_v1/INTERPRETATION.md)及[结果图](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_score_register_common_v1/figures/score_read_path.png)。

## 当前证据边界

wholeoneadd、constant-P bypass的双shape双O性能、固定skip普通counter，以及wholeoneadd四组独立memory captures均已完成并归档。匹配row_sum探针也已完成局部R/W/T交换验证。进一步删除scale值通信、跳过内部stats-empty等待、配对省去稳态score-drain通知，以及独立后移QK0完成等待的双shape性能、普通counter及输出身份验证均已完成；QK0等待后移也已在完整FA上重新做精度和性能对照，未复现诊断版收益，匹配MMA角色探针进一步观测到等待转移。constant-P/local-scale/Oskip自身的普通memory/TMA/SMEM捕获已补齐。constant-P仍是宽诊断；保留128 ADD/64 pack的score读取路径隔离已完成，包含地址/路由块且增加驻留依赖，尚不能称为仅删除四条load。1CTA供给的预驻留MMA、SF刷新/目的地址、TMA与双次复用对照，以及完整exp消融均已完成；QK1跨迭代等待后移仍未运行。

现有证据支持多个算术、数据搬运与握手阶段共同影响流水推进；不足以唯一指定最终瓶颈或把各组件收益直接相加。后续残余流水隔离应继续控制真实MMA工作量、固定O策略、明确统计单位，并把普通counter与有扰动的局部探针分开。
