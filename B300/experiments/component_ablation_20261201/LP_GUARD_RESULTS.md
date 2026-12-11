# LP O correction 三策略实测

两个性能 shape 都是 B1、H40、D128。预热10次、正式2次，表内仅 NSYS 主 kernel GPU 时长，取两个样本中的最小值；量化、JIT、主机循环、启动等待和同步不计入。

| S | native 两次 / 最优 ms | 强制 skip 两次 / 最优 ms | 强制 execute 两次 / 最优 ms |
|---:|---:|---:|---:|
| 170100 | 251.994840, 266.896502 / **251.994840** | 247.863711, 263.468140 / **247.863711** | 301.404695, 309.899026 / **301.404695** |
| 510300 | 2513.253485, 2514.840060 / **2513.253485** | 2441.706494, 2446.350617 / **2441.706494** | 2857.162870, 2853.168627 / **2853.168627** |

| S | native→skip 时延下降 | execute−skip | execute 相对 native |
|---:|---:|---:|---:|
| 170100 | 1.64% | 53.540984 ms | +19.61% |
| 510300 | 2.85% | 411.462133 ms | +13.52% |

**边界：这是 O rescale 条件体的影响，不是完整 O correction 角色开销。** 两处 guard 只改变是否执行各83条的条件体（2 R2UR、8 LDTM.x16、64 FMUL2、8 STTM.x16、1 store fence）；stats等待、scale加载、比较/ballot、同步释放全部保留，首个KV tile本来就不做rescale。

native/execute 在 q8193 和两个大shape输出均逐字节一致；三个策略均通过实际加载的完整机器码与所选NCU SASS核验。skip仅有限且重复一致，会破坏FA数学结果，不能把它的吞吐当成正确FA性能。

q8193 skip 对 native：relative L2=1.023651，cosine=0.829141，max_abs=0.840820。

这些是分别进行的短批最优观测值，非ABBA、非独占或严格因果估计。监控覆盖整个进程，包括准备阶段；采样可能漏掉短暂外部工作。

S170100 的 native、skip 两次样本各自相差约6%，大于 native→skip 最优值之间1.64%的差异。因此该小差值只能作为这次观测，暂不能认定为可稳定复现的净收益；全execute带来的较大差异也仍需要匹配批次复测才能形成严格因果结论。

| 策略/S | 采样可用于空档比较 | 监控标签 |
|---|---|---|
| native/170100 | True | NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_PROFILED_PROCESS, CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES |
| native/510300 | True | NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_PROFILED_PROCESS, CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES |
| skip/170100 | True | NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_PROFILED_PROCESS, CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES |
| skip/510300 | True | NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_PROFILED_PROCESS, CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES |
| execute/170100 | True | NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_PROFILED_PROCESS, CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES |
| execute/510300 | True | NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_PROFILED_PROCESS, CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES |

12个主核全部 grid=(148,1,1)、block=(512,1,1)、动态SMEM190464 B、静态SMEM0 B。原始149文件及每个文件SHA清单、六份NSYS SQLite、三份NCU报告保存在同目录；CPU重新读取12个主核时长与报告JSON完全相符。

归档SHA256：`bed3380ea9915b62e7f123f800061db731fe56c5be427bbc7a9afd984a21434c`。结构化结果见 `SUMMARY.json`。
