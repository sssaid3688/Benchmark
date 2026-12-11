# LP-FA4：去除稳态 scale 值通信

两臂均以 constant-P + O-skip 为基础，属于改变 FA 数学的诊断。处理版删除 steady scalar TMEM store/load 和专用 fence，correction 本地取 1；不删除 stats-full/empty、P+O、Sready 或首尾握手。

127/129/257/8193 四个 H40 shape 均与控制版本逐位一致，两个目标大 shape 也在同进程、同量化输入上调用控制 AOT 对照并逐位一致。小 shape 有16/32/40条静态MMA的自动特化，长shape审计版本为48条；没有把小shape错误套成大shape代码。

## 主 kernel 性能

每个批次10次预热、2次正式测量；只用NSYS设备主kernel时长。下表给本次全部合格样本最小值，不宣称稳定净收益。

| Shape | 保留通信 ms | 本地 scale=1 ms | 最小时延减少 |
|---|---:|---:|---:|
| (1,40,170100,128) | 209.295435 | 207.896692 | 0.668% |
| (1,40,510300,128) | 2149.697300 | 2168.635024 | -0.881% |

全部正式样本：

| S | 版本 | 批次 | 两次 ms | 原始 eligible |
|---:|---|---|---|---|
| 170100 | control | perf_control_170100_v1 | 209.295435, 216.371512 | True |
| 510300 | control | perf_control_510300_v1 | 2166.335249, 2176.918341 | False |
| 510300 | control | perf_control_510300_v2 | 2149.697300, 2183.582421 | True |
| 170100 | local_scale | perf_local_scale_170100_v1 | 207.896692, 215.697673 | True |
| 510300 | local_scale | perf_local_scale_510300_v1 | 2168.635024, 2193.984098 | True |
| 510300 | local_scale | perf_local_scale_510300_v2 | 2182.072926, 2179.185353 | True |

长shape control_v1确实观察到其他GPU任务，保留原记录并排除。重测的control_v2/local_scale_v2均合格；这组配对最小值为2149.697300/2179.185353 ms。表首的local_scale最小2168.635024 ms来自另外一批合格样本，不能把跨批次差值当作严格因果。短shape两样本内波动也大于其约0.67%的最小值差。没有看到稳定的大幅时延收益。

## 普通计数器与实际删除量

| S | 周期减少 | TC active 前→后 | cycles/逻辑步 前→后 | 推导MHz 前→后 |
|---:|---:|---|---|---|
| 170100 | 0.800% | 66.38% → 66.92% | 1542.642 → 1530.298 | 1753.460 → 1735.169 |
| 510300 | 0.862% | 66.42% → 66.99% | 1541.793 → 1528.504 | 1525.128 → 1502.819 |

四组counter均未观察到其他GPU进程，配置均为2032/3996 MHz、1100 W。运行频率仍会变化；NCU与NSYS是不同捕获，不能把一次频率精确套到另一批最优时延。

两个shape的FP8 MMA ops及tensor指令数分别完全相同。删掉的标量读取和写入raw差分均精确等于 `8*C*(N−1)`：短282598400、长2543386880。处理版剩余raw LDT为27238400/81674240，即 `1024*C`；raw STT为4524979200/40704399360，即 `128*C*N`。这证明该标量通路确实消失，同时保留原P写入量；raw单位不能无条件换算成物理字节。

实际48条MMA、24条UTCCP、12条TMA load、4条TMA store、18条UTCBAR、8条P STTM.x8以及全部named/sync指令数量相同；REG128、STACK0，无LDL/STL。原2条scalar LDTM与1条STTM消失。编译器把ballot改为 `VOTEU.ANY !PT`，对应条件恒假，因此两处O body仍跳过；O body机器码本身仍在。详见static_review.json。

结论：在已大幅简化softmax的constant-P母本上，scale值通信仅释放约0.8%的周期，TC active仍约67%；它不能解释余下约三分之一的非TC活跃时间。下一步应单独测试内部stats-empty等待。此结论不等于全部同步都是瓶颈，也不等于原始正确FA能直接用本地1替换动态scale。

## 证据与下一步

SUMMARY.json含全部20批结果路径、SHA、原监测标签与派生量。static_review.json记录O条件和保留的同步数量。失败的smoke_v1/v2及对应旧driver保留，未当作通过门；正式门为smoke_v3/gate.json。identity_control虽观察到外部任务，但仅用于完整机器码身份验证，不使用其时延。

NEXT_INTERIOR_WAIT_DESIGN.md提出只省去内部稳态empty等待，保留first/last、所有release及phase翻转；30组抽象DAG检查通过，但尚未实施或运行，不能当成CUDA同步合法性证明。
