# LP softmax0 v2：实际流水图与证据

主代理在B300上完成GPU精度和H40两shape ABBA；本子任务仅CPU构建、机器码审计、下载、解码与绘图。原v1及独立gate均保留。

## 先看图

`figures/index.html`内嵌四张SVG和阶段统计，可独立打开。另有每图PNG/SVG、`segments.csv`、`summary.json`及原始`probe_170100.json`/`probe_510300.json`。图由实际globaltimer整数时间戳生成，不是手工虚构流水。绝对timestamp约1.8×10^18 ns，先做整数差再转微秒绘图，避免浮点丢掉几十ns的细节。

另有[跨stage依赖说明](STATS_EMPTY_DEPENDENCY.md)和[源码依赖图](stats_empty_dependency.svg)。该图是协议模型，明确区分于上述实测时间轴，不以箭头长度表示时延。

每shape取第一个probe批次的**最后一次launch**，CTA0/head0/Q-work0/lane0；early j8–15，late j(N−16)–(N−9)，每窗8步。上图是真实相对时间轴，下图把各step起点对齐比较四段。其余CTA/warp、MMA实际执行、loader实际传输未采样；不要在图中补出看似完整但未测得的条带。

## 局部阶段均值

全部单位ns，跨度包含探针和该程序段的控制指令。

| S | 窗口 | S wait | S就绪到P发布程序 | row_sum程序 | stats-empty wait |
|---:|---|---:|---:|---:|---:|
| 170100 | early8–15 | 72 | 624 | 156 | 692 |
| 170100 | late1313–1320 | 60 | 644 | 196 | 164 |
| 510300 | early8–15 | 72 | 648 | 148 | 732 |
| 510300 | late3971–3978 | 64 | 688 | 216 | 140 |

此局部样本中，S等待多为32–96ns短跨度，说明到达检查时S通常已准备好，**不证明所有CTA没有等待QK**。early可见较长stats-empty等待，late显著下降。该等待保护可复用统计槽，涉及另一个Q stage与correction握手；不能直接叫O correction算术时延。自然rescale的early/late变化是待交叉验证的解释，v2本身没有记录correction flag，不能仅凭这四列确定原因。

row_sum在P发布之后、empty等待之前完成；它可能与其他角色进度重叠。把row_sum本地跨度直接乘全部迭代数当成整核可省时延，会忽略这段重叠。是否暴露在critical path，需要结合独立组件消融及其他角色/协议证据。

## 精度与插桩扰动

H40的127/129/257/8193全部通过独立参考门，off/on逐位相同，8193真实记录完整。S170100/S510300各按off/on/on/off采样，预热10次，每批2个主核；使用主核GPU时长，量化、JIT、启动/等待、buffer归零和检查不计入。

| S | off最佳ms | probe最佳ms | 最佳观测值之比 |
|---:|---:|---:|---:|
| 170100 | 253.151493 | 257.953433 | +1.896864% |
| 510300 | 2512.749726 | 2524.091231 | +0.451358% |

这些是本轮有限样本的观测，不是无噪声的固定探针成本，也不是全局最优。用于绘图的是各first-probe批次最后一次launch；性能表最佳值与图不保证来自同一次launch。

短shape原监控0/1/3批的eligibility为false，根因是末尾pmon无header全dash空记录、GPU0%、自有dying进程NoData；原标签保留，由主代理的独立监控审计说明，本文不将其改称外部干扰。长shape四批原eligible均true，也不声称独占。

## 实际机器码与顺序

S8193 off完整`.text`依旧与原baseline逐字相同，SHA `53669f419badbb2cda14d2b69a4c503b7a531083a3596abd4a33af624b5b44d2`。probe静态4208条对off4048条（+3.9526%）；REG128、STACK0、静态SHARED1024均相同，无LDL/STL。GLOBALTIMER为10个静态点，包含首步/steady两个代码副本。BSSY/BSYNC重汇合计数各保持1；主要MMA/TMA/TMEM和SYNCS静态计数保持；WARPSYNC1→2，仍不能声称编译后二进制仅多timer。

steady路径实际SASS边界（8193特化的PC，不硬编码到其他cubin）：

- S wait：0xabb0 timer，0xac30 TRYWAIT/0xac40失败转慢等待，0xac60 timer返回。
- P发布：0xbee0 STTM.x8、0xbef0 fence、0xbf00 arrive，之后0xbf10 timer。
- row_sum后：最终FADD在0xc350，0xc360 timer；empty TRYWAIT在0xc3a0，0xc3c0 timer在等待返回之后。

这些具体位置支持图中四个程序/等待边界。timer前后仍有地址准备、store与控制开销，不能等同孤立指令延迟。实际导出对象由同一forward缓存项导出；未使用NCU去profile含globaltimer的probe。CUBIN/SASS证据完整，PTX仍未产生，不宣称拥有PTX输出。

`lp_timeline_probe_v2_smoke_binary_20261202_v1.tar.gz`完整保存smoke及离线binary审计，1038545B，SHA `bbae7c7b91a76feb570e51402ab7ccde134dcbe34adc373e65312ed2b20426b6`。

随后已对H40两shape全部8份实际AOT对象做同样CPU审计：off完整text仍全部等于原baseline；probe每份4208条、REG128/STACK0、无local spill。两shape窗口常量使probe函数SHA不同，不能套用8193函数身份。`H40_ACTUAL_BINARY_AUDIT.json`保存逐份哈希。全部8个NSYS批次共16个主kernel确认实际grid148、block512、dynamic SMEM190464B、CUPTI static SMEM0；cuobjdump的SHARED1024是另一个资源字段，不与CUPTI static字段混作一项。

v1/v2、两shape共4套ABBA原始对象/NSYS/SQLite/日志/telemetry已完整下载到`abba_evidence/`；归档`lp_timeline_h40_abba_both_versions_20261202_v1.tar.gz`为2223061B，SHA `ff460f99aea925f4ac3c9929fa4ae30a75dee7accffb507f67df1a3531e20e48`，本地已校验。
