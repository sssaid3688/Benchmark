# TMA 操作数供给微基准

M128/N128/K128、1CTA MXFP8，每组4条K32 MMA、2次512B SF复制。SS的A来自SMEM；TS的A来自TMEM。B由常驻SMEM或真实二维TMA输入。每种SS/TS和stage组合内，resident/TMA模式使用同一GPU函数机器码，保留producer与consumer的full/empty协议。block512、动态SMEM190464B，寄存器56且无local spill。

预热10次，正式2次；每次取最慢CTA内部clock64，再取两次最小值。按256/1024/4096组拟合cycles/group，原始周期、样本选择、残差全部保留于SUMMARY.json。计时包括consumer等待和MMA最终完成，不含初始化、输出、host或launch。producer可提前预取首stage；拟合截距不能解释为单条指令延迟。

| 路径 | stages | 常驻B | TMA pool1 | pool8 | pool64 | pool256 |
|---|---:|---:|---:|---:|---:|---:|
| SS | 1 | 676.007 | 1243.293 | 1236.407 | 2037.695 | 2029.661 |
| SS | 2 | 358.000 | 605.611 | 604.872 | 1096.474 | 1102.464 |
| SS | 4 | 284.001 | 449.603 | 444.452 | 712.310 | 716.813 |
| TS | 1 | 646.007 | 1213.556 | 1206.577 | 2028.287 | 2018.354 |
| TS | 2 | 273.333 | 601.947 | 597.391 | 1084.973 | 1084.705 |
| TS | 4 | 272.000 | 439.470 | 439.601 | 711.147 | 711.735 |

上表单位cycles/K128组，grid148且每CTA实际落在不同SM。grid1结果另存SUMMARY.json。不同stage是不同编译函数；stage对比是整个供数流水配置的效果，不能说只删了一条等待指令。

SMEM中B已驻留仍有stage/full/empty协议。上表给出每种配置的实测斜率；即使不含softmax，完整供数、stage复用和完成协议仍会拉开与256-cycle纯MMA服务斜率的距离。差值不是某个SMEM或HBM端口的独立服务时间。

变化输入smoke192条、性能矩阵360条均逐元素精确通过；每次warmup同样校验。变化输入在不同tile使用不同B和SF，使读旧stage错误可被发现。性能模式所有tile数学内容相同而地址变化，避免把输入变化当成供数开销。

| 路径 | stages | TMA | pool | raw TMA GB | DRAM GB | L2 hit % | 观测审核 |
|---|---:|---:|---:|---:|---:|---:|---|
| SS | 1 | 0 | 1 | 0.000000 | 0.000184 | 65.57 | ORIGINAL_PASS |
| SS | 1 | 1 | 1 | 2.560623 | 0.000175 | 98.48 | ORIGINAL_PASS |
| SS | 1 | 1 | 256 | 2.560623 | 2.561477 | 3.32 | ORIGINAL_PASS |
| SS | 4 | 0 | 1 | 0.000000 | 0.000190 | 65.49 | ORIGINAL_EXCLUSION_RETAINED |
| SS | 4 | 1 | 1 | 2.560623 | 0.000199 | 98.47 | ORIGINAL_EXCLUSION_RETAINED |
| SS | 4 | 1 | 256 | 2.560623 | 2.560776 | 3.32 | PASS_EXACT_EMPTY_ROW_SCHEMA_REVIEW |
| TS | 1 | 0 | 1 | 0.000000 | 0.000166 | 65.84 | ORIGINAL_EXCLUSION_RETAINED |
| TS | 1 | 1 | 1 | 2.560623 | 0.000176 | 98.48 | ORIGINAL_PASS |
| TS | 1 | 1 | 256 | 2.560623 | 2.560737 | 3.32 | PASS_EXACT_EMPTY_ROW_SCHEMA_REVIEW |
| TS | 4 | 0 | 1 | 0.000000 | 0.000178 | 65.52 | ORIGINAL_EXCLUSION_RETAINED |
| TS | 4 | 1 | 1 | 2.560623 | 0.000220 | 98.48 | ORIGINAL_EXCLUSION_RETAINED |
| TS | 4 | 1 | 256 | 2.560623 | 2.560691 | 3.32 | PASS_EXACT_EMPTY_ROW_SCHEMA_REVIEW |

NCU固定1024组×148CTA，所有捕获实际MMA ops=635655159808、tensor指令606208、SF wavefront1212416；SS的A/B SMEM wavefront各19398656，TS的A为0而B不变。TMA模式303104条TMA；resident为0。全部实际捕获的完整函数字节与编译产物一致。NCU含初始化和输出，且采用3遍replay，不能把其整kernel active百分比直接当成内部循环占比。

DRAM列为dram__bytes.sum总读写流量，不是纯读流量。pool1的DRAM流量很少且L2总命中约98.5%；已采集的校准版pool256约2.56GB、L2总命中约3.32%，与TMA有效载荷相近。这里仅判断这组捕获的数据来源；两个完整FA shape的Q/K/V重用、调度及缓存行为不同。原监控标签未改写；缺头但可用同一次采样已验证空行格式核验的记录，单独列补充审核，无法核验则保留排除。采样不能保证绝对独占。

关键限制：微基准每次K128 MMA组都搬一份B/SF；LP-FA4同一K/V tile供两个Q块复用。这里没有完整QK→softmax→PV依赖，不能把2×SS+2×TS斜率相加得出完整FA步长，也不能用pool大小冒充170100或510300 shape。下一步需要匹配B复用再回到两个完整shape验证。

SF布局校准：16×32字节盒改为32×16，host每tile分配从512B改为1024B，其中只读512B；GPU坐标代码、六个完整GPU函数机器码都与父版本相同。实际TMA读数从每组17408B变成16896B，与16384B的B加512B的SF一致。这说明原始读取量差别与host tensor-map布局相关，不是额外MMA工作；不将raw计数擅自等同逻辑字节。
