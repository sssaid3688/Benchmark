# 下一步：匹配TMA的操作数供给

状态：原始TMA输入、SF二维布局校准、runtime双次复用和展开双次复用四套对照已完成，见TMA_SUPPLY_FINDINGS_20261202.md。下面保留原始设计与解释边界；后续重点是完整FA的score读取和依赖隔离。

## 第一项：保留数据供给和MMA的匹配对照

保持M128/N128/K128、cta_group::1、block512和190464B动态SMEM。SS保持Q类A预驻留，只让B与其scale通过TMA输入；TS保持A预驻留，用同样B供给。优先复用本地CUTLASS的2D tensor-map与swizzle布局，不用普通global load或裸1D bulk copy冒充LP的TMA数据路径。

用独立producer warp、2/4个SMEM stage和明确的full/empty barrier。每个stage的MMA完成后才允许producer覆盖B/SF；SF的SMEM→TMEM复制与MMA由同一warp发出。所有MMA都贡献到最终输出；输入按stage/迭代变化，必须能暴露读旧buffer或过早复用问题。

先做逐stage等待的正确控制，再允许stage并行。每次只改变一个供给或等待条件，验证MMA/TMA/UTCCP动态数量和实际机器码。没有TMA的对照应保留相同producer/consumer通知协议，避免把删搬运同时删同步当作纯TMA收益。重新编译的对照需要重新匹配，不能用现有单累加循环的固定项代替。

## 第二项：供给规模与缓存来源

grid1与grid148分别测；每CTA的B+SF source pool可从1/8/64/256个tile递增。全卡总有效数据约2.5/20/160/640MB，用实际L2/DRAM/TMA计数确认来源，不能只按容量推断命中。每组测试预热10次、正式2次，取主kernel设备或内部稳定循环的最优值，明确二者边界。初始化、host循环和launch不计入内部周期。

一开始不把source pool的大小冠以170100或510300 shape；完整LP的Q、head、持久化调度和跨CTA重用不同。微基准提出候选后，必须在(1,40,170100,128)和(1,40,510300,128)的原生/诊断kernel上分别验证。报告同时列实际频率、有效FA ops与padding MMA ops，避免将降频/缓存变化误算成组件收益。

## 必须保留的解释限制

SF scratch相同流量对照只分离目的地址/消费关系，不单独证明某个SMEM端口的峰值；TS的零斜率增量不等于零固定开销。2SS+2TS的独立斜率不能不加验证地线性叠加成LP整步时延。

完整 exp 已增加源级重新编译对照：exp→max 和 exp→identity；后者实际只减少256条静态EX2（128条稳态），其他 opcode 数量不变，当前双shape性能及普通计数器证据在 lp_full_score_mov_cpu_v1。旧 exp68 仍只能解释部分删除。严格score-load-only仍需保留原128条ADD、64条pack及其他协议，不可使用constant-P宽删减冒充。
