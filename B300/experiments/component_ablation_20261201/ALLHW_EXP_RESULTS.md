# B300 全硬件 exp 与现有分流版本对比

2026-12-01。原基线为当前 native LD.RED32，64 个 score/thread 中 52 个使用 MUFU，12 个使用多项式。对照仅移除 `MXFP8_FA4_MUFU_SPLIT` 宏，64 个全部使用硬件 `ex2.approx.ftz.f32`。源码、其余宏、架构、编译优化选项不变；先重建基线并核验所有 device function 机器字逐位一致。

## 精度

两臂在 B=1/H=16/D=128、S=129/8193/16385、非因果上均通过 O/LSE golden，输出均有限。不同 exp 近似的摘要不同属于预期。

| S | 分流 O max diff | 全硬件 O max diff | 分流 LSE max diff | 全硬件 LSE max diff |
|---:|---:|---:|---:|---:|
| 129 | 0.004028 | 0.001312 | 0.000017 | 0.000001 |
| 8193 | 0.000708 | 0.000179 | 0.000014 | 0.000007 |
| 16385 | 0.000408 | 0.000141 | 0.000014 | 0.000010 |

## 主 kernel 性能

每臂预热 10 次，ABBA 顺序每次 10 个正式样本，每臂合计 20 个。以下取最优；NSYS GPU 时长不包含 host loop/launch gap。全程无外部 GPU 作业。

| Shape | 分流 ms | 全硬件 ms | 吞吐提升 | 中位数吞吐提升 |
|---|---:|---:|---:|---:|
| (1,16,8193,128) | 0.415074 | 0.390530 | 6.285% | 6.218% |
| (1,16,170100,128) | 135.772067 | 127.397429 | 6.574% | 5.720% |
| (1,16,510300,128) | 1216.440907 | 1189.240952 | 2.287% | 2.726% |

在这些配置下，原有软件 exp 分流比例对 B300 已经不是较优选择。全硬件版本同时提高了性能和本组精度。这是可保持 attention 数学意义的实现对照，与故意删去计算的 NOP 探针不同。尚未覆盖所有输入分布与 shape，不自动改生产默认或推送。

收益随 shape 变化明显，不能把整个 kernel 的差值直接叫作 MUFU 单元耗时，也不能据此认为 exp 翻倍就应该使 kernel 翻倍。需继续看软件多项式的资源负担、softmax 与 MMA 的流水等待，以及大 shape 下的片上/片外数据路径。

## 静态与运行身份核验

每个稳态 softmax 副本：MUFU.EX2 增加 12 条；移除 12 FMNMX、18 FADD2、18 FFMA2、12 LEA 和 1 MOV。ResidualMask 有两个副本，变化乘二。其他 opcode 计数相同，包括 MMA、TMA、LD.RED、load/store；local spill 指令计数保持 62，warp register 配额保持原值。静态相同不替代动态路径检查。

两臂 NCU 普通三指标报告均唯一包含预期完整机器码，另一臂不存在。Launch 属性保持 512 threads、128 static registers、179632 bytes dynamic SMEM。全部样本、误差和摘要见 `allhw_runs.json`，计算汇总见 `allhw_summary.json`，构建记录见 `allhw_build_manifest.json`；远端保留原始编译日志、SASS、NCU、NSYS 与 telemetry。
