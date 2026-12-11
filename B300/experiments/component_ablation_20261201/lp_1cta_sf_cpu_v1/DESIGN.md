# 单 CTA scale 供给对照

从已通过精度与SASS核验的单CTA MMA基准派生，单独目录。每个SS/TS的三个模式共用同一函数机器码，通过runtime sf_mode选择是否执行两次4x32dp128bit UTCCP；这是原LP实际采用的规格，每组读1024B scale SMEM。其他MMA、提交/完成等待、初始化、输出检查、资源配置和timing区间共同保留。

mode0常驻scale，mode1每K128组刷新相同scale，用于性能；mode2在相邻组交替两个非零scale，用于验证复制与复用顺序。它们都只测同一个数据tile的循环，不是完整FA。正式2次、预热10次；所有输出与host逐元素精确比较。最终dynamic counter需证明mode1多出的UTCCP及SMEM流量，而MMA ops保持。

SF SMEM两份各512B，dst为TMEM320..323与336..339，互不与accumulator0..127或TS A384..415重叠。发出copy和MMA的是同一warp同一thread，遵循tcgen05.cp→mma以及mma的A/metadata读取→cp写入配对顺序；SMEM初始化经fence.proxy.async和CTA同步后仅被读取。源SF随组交替的正确性门用于暴露覆写/读取顺序错误。

官方依据：PTX ISA §9.7.18.6.2（https://docs.nvidia.com/cuda/parallel-thread-execution/index.html#tcgen05-memory-consistency-model）。不添加额外copy完成wait来人为串行化原本可流水的路径。

状态：已完成。288条smoke与384条矩阵正式记录通过，动态MMA/SF流量核验通过；见SUMMARY.json和RESULTS.md。
