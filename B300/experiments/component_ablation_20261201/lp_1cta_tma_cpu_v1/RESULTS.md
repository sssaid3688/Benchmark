# TMA 操作数供给微基准

M128/N128/K128、1CTA MXFP8，每组4条K32 MMA、2次512B SF复制。SS的A来自SMEM；TS的A来自TMEM。B由常驻SMEM或真实二维TMA输入。每种SS/TS和stage组合内，resident/TMA模式使用同一GPU函数机器码，保留producer与consumer的full/empty协议。block512、动态SMEM190464B，寄存器56且无local spill。

预热10次，正式2次；每次取最慢CTA内部clock64，再取两次最小值。按256/1024/4096组拟合cycles/group，原始周期、样本选择、残差全部保留于SUMMARY.json。计时包括consumer等待和MMA最终完成，不含初始化、输出、host或launch。producer可提前预取首stage；拟合截距不能解释为单条指令延迟。

| 路径 | stages | 常驻B | TMA pool1 | pool8 | pool64 | pool256 |
|---|---:|---:|---:|---:|---:|---:|
| SS | 1 | 676.007 | 1286.682 | 1263.359 | 2033.388 | 2030.303 |
| SS | 2 | 358.000 | 615.395 | 614.120 | 1098.368 | 1105.807 |
| SS | 4 | 284.000 | 450.722 | 445.654 | 712.263 | 716.330 |
| TS | 1 | 646.007 | 1256.443 | 1231.281 | 2020.651 | 2021.178 |
| TS | 2 | 273.333 | 621.028 | 607.568 | 1083.784 | 1088.809 |
| TS | 4 | 272.000 | 441.438 | 440.412 | 709.194 | 713.317 |

上表单位cycles/K128组，grid148且每CTA实际落在不同SM。grid1结果另存SUMMARY.json。不同stage是不同编译函数；stage对比是整个供数流水配置的效果，不能说只删了一条等待指令。

SMEM中B已驻留仍有stage/full/empty协议。上表给出每种配置的实测斜率；即使不含softmax，完整供数、stage复用和完成协议仍会拉开与256-cycle纯MMA服务斜率的距离。差值不是某个SMEM或HBM端口的独立服务时间。

变化输入smoke192条、性能矩阵360条均逐元素精确通过；每次warmup同样校验。变化输入在不同tile使用不同B和SF，使读旧stage错误可被发现。性能模式所有tile数学内容相同而地址变化，避免把输入变化当成供数开销。

| 路径 | stages | TMA | pool | raw TMA GB | DRAM GB | L2 hit % | 观测审核 |
|---|---:|---:|---:|---:|---:|---:|---|
| SS | 4 | 1 | 1 | 2.638217 | 0.000207 | 98.51 | ORIGINAL_PASS |

NCU固定1024组×148CTA，所有捕获实际MMA ops=635655159808、tensor指令606208、SF wavefront1212416；SS的A/B SMEM wavefront各19398656，TS的A为0而B不变。TMA模式303104条TMA；resident为0。全部实际捕获的完整函数字节与编译产物一致。NCU含初始化和输出，且采用3遍replay，不能把其整kernel active百分比直接当成内部循环占比。

DRAM列为dram__bytes.sum总读写流量，不是纯读流量。pool1的DRAM流量很少且L2总命中约98.5%；已采集的校准版pool256约2.56GB、L2总命中约3.32%，与TMA有效载荷相近。这里仅判断这组捕获的数据来源；两个完整FA shape的Q/K/V重用、调度及缓存行为不同。原监控标签未改写；缺头但可用同一次采样已验证空行格式核验的记录，单独列补充审核，无法核验则保留排除。采样不能保证绝对独占。

关键限制：微基准每次K128 MMA组都搬一份B/SF；LP-FA4同一K/V tile供两个Q块复用。这里没有完整QK→softmax→PV依赖，不能把2×SS+2×TS斜率相加得出完整FA步长，也不能用pool大小冒充170100或510300 shape。下一步需要匹配B复用再回到两个完整shape验证。
