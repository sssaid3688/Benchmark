# B/SF 供数复用一次与两次：相同机器码配对

两种runtime模式使用同一函数：一份B/SF通过TMA到达stage，reuse=1计算一份独立累加器，reuse=2计算两份；后者完成后才释放stage。所有累加器结果完整输出校验。A值相同、实际MMA A读取次数翻倍；每组MMA的两次SF复制也保留。寄存器由函数共用，无local spill，动态SMEM190464B、block512。

下面单位为拟合cycles/K128 MMA组（每个B stage的周期斜率除以复用次数）。grid148，每CTA实际使用不同SM；grid1及全部原始样本、截距、拟合残差另存SUMMARY.json。10次预热、2次正式，先取每次最慢CTA内部clock64，再取两次最小值；不包含host/launch、初始化、输出校验。

| 路径 | stage | B 来源 | reuse1 | reuse2 | 每MMA组周期减少 |
|---|---:|---|---:|---:|---:|
| SS | 1 | 常驻SMEM | 700.001 | 492.003 | 29.714% |
| SS | 1 | TMA pool1 | 1276.236 | 779.719 | 38.905% |
| SS | 1 | TMA pool256 | 2048.591 | 1179.333 | 42.432% |
| SS | 2 | 常驻SMEM | 369.501 | 326.000 | 11.773% |
| SS | 2 | TMA pool1 | 643.833 | 404.695 | 37.143% |
| SS | 2 | TMA pool256 | 1122.847 | 627.420 | 44.122% |
| SS | 4 | 常驻SMEM | 366.751 | 325.001 | 11.384% |
| SS | 4 | TMA pool1 | 442.413 | 325.000 | 26.539% |
| SS | 4 | TMA pool256 | 722.291 | 385.064 | 46.689% |
| TS | 1 | 常驻SMEM | 682.968 | 453.501 | 33.599% |
| TS | 1 | TMA pool1 | 1224.414 | 739.383 | 39.613% |
| TS | 1 | TMA pool256 | 2021.354 | 1134.770 | 43.861% |
| TS | 2 | 常驻SMEM | 314.002 | 256.001 | 18.471% |
| TS | 2 | TMA pool1 | 601.745 | 375.410 | 37.613% |
| TS | 2 | TMA pool256 | 1091.918 | 602.575 | 44.815% |
| TS | 4 | 常驻SMEM | 315.501 | 255.999 | 18.859% |
| TS | 4 | TMA pool1 | 442.549 | 256.001 | 42.153% |
| TS | 4 | TMA pool256 | 713.759 | 372.326 | 47.836% |

384条smoke、720条性能矩阵正式记录逐元素精确通过；每次warmup也校验。变化输入按tile切换B和SF，覆盖stage与phase复用。未启动第二个并行GPU实验、未调整clock/power或控制其他进程。

普通NCU固定1024个B stage×148CTA。reuse1/2的MMA指令为606208/1212416，FP8 ops为635655159808/1271310319616，SF wavefront为1212416/2424832。SS MMA A/B读计数、TS MMA B读计数恰好翻倍，TS A的SMEM读仍为0。TMA仍是303104条、2560622592B；常驻模式两者为0。18份报告的实际完整函数字节匹配，stage4的配对函数字节相同。

| 路径 | stage | TMA | pool | reuse | DRAM GB | L2 hit % | 观测审核 |
|---|---:|---:|---:|---:|---:|---:|---|
| SS | 1 | 0 | 1 | 2 | 0.001437 | 65.88 | ORIGINAL_PASS |
| SS | 1 | 1 | 1 | 2 | 0.001164 | 97.15 | ORIGINAL_PASS |
| SS | 1 | 1 | 256 | 2 | 2.561082 | 5.05 | ORIGINAL_PASS |
| SS | 4 | 0 | 1 | 1 | 0.001250 | 65.88 | ORIGINAL_PASS |
| SS | 4 | 0 | 1 | 2 | 0.001306 | 65.92 | ORIGINAL_PASS |
| SS | 4 | 1 | 1 | 1 | 0.001310 | 97.11 | ORIGINAL_PASS |
| SS | 4 | 1 | 1 | 2 | 0.001400 | 97.12 | PASS_EXACT_EMPTY_ROW_SCHEMA_REVIEW |
| SS | 4 | 1 | 256 | 1 | 2.560979 | 5.05 | ORIGINAL_PASS |
| SS | 4 | 1 | 256 | 2 | 2.560705 | 5.05 | ORIGINAL_PASS |
| TS | 1 | 0 | 1 | 2 | 0.001372 | 65.80 | ORIGINAL_PASS |
| TS | 1 | 1 | 1 | 2 | 0.001442 | 97.15 | ORIGINAL_PASS |
| TS | 1 | 1 | 256 | 2 | 2.561569 | 5.05 | PASS_EXACT_EMPTY_ROW_SCHEMA_REVIEW |
| TS | 4 | 0 | 1 | 1 | 0.001466 | 66.16 | ORIGINAL_PASS |
| TS | 4 | 0 | 1 | 2 | 0.001331 | 65.86 | ORIGINAL_PASS |
| TS | 4 | 1 | 1 | 1 | 0.001479 | 97.13 | ORIGINAL_PASS |
| TS | 4 | 1 | 1 | 2 | 0.001464 | 97.11 | PASS_EXACT_EMPTY_ROW_SCHEMA_REVIEW |
| TS | 4 | 1 | 256 | 1 | 2.561027 | 5.05 | PASS_EXACT_EMPTY_ROW_SCHEMA_REVIEW |
| TS | 4 | 1 | 256 | 2 | 2.560827 | 5.05 | PASS_EXACT_EMPTY_ROW_SCHEMA_REVIEW |

DRAM列为dram__bytes.sum总读写流量，不是纯读流量。NCU为3遍replay且包含初始化和输出；原始观测标签保留。补充空行格式审核仍不足的counter只用于工作量和代码身份，不用其duration或active作为干净性能样本。干净内部周期来自通过监控的matrix。

限制：只匹配B复用次数，仍缺少完整FA的QK→softmax→PV和O依赖。reuse2与reuse1的MMA总工作量不同，表中是按每组MMA归一后的供数吞吐，不是相同数学工作被删除的FA加速比。不能把2×SS+2×TS斜率相加，宣称完整FA必然达到该上限。
