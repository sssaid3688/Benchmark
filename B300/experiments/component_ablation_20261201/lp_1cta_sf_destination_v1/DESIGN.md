# SF复制目的地址对照

上一轮SF刷新使SS大批量斜率从256升到约284 cycles，TS斜率仍约256。下一步同一函数机器码中比较mode1 live与mode3 scratch：每组同样两次4x32dp128bit复制、同样源SMEM、同样MMA与同步，仅改变复制目的TMEM是否被紧随的MMA读取。

live为320..323及336..339；scratch为352..355及368..371，避开accumulator0..127、live SF和TS A384..415。scratch最终每个word在计时结束且commit完成后全部检查。mode0作为新二进制的无复制对照；mode2交替scale仅为精度检查。每个SS/TS三种性能模式共用二进制，不能拿之前版本的mode0替代本版对照。

这仍是独立微基准，不能当作完整FA速度或证明整个SMEM端口饱和。若scratch斜率恢复而live不恢复，证据倾向SF发布/消费依赖而非复制流量自身；若二者都保留开销，继续查共享资源竞争。保留实际结果，不预设结论。

状态：已完成。384条smoke与576条矩阵正式记录通过，6份动态counter核对MMA与复制工作量；见SUMMARY.json和RESULTS.md。
