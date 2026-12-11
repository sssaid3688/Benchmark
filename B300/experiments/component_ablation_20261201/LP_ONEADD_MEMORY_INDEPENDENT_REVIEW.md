# oneadd 内存计数独立复核

四组 oneadd / fixed O skip 内存报告均通过 CPU 独立复核：从原始 NCU 文件重新导出 SASS 和 CSV，完整函数机器字、全部指令、所选 cubin、当前 shape 的 host 对象、指标数值/单位、replay 次数均匹配。由原始 telemetry 与 process events 重算的监控分类也完全一致；未启动任何 GPU 计算。

**TMA、UTCCP、MMA A/B 的工作量保留，但 HBM 流量没有保留。** 长 shape 的 HBM 字节数从历史 native 的 1.7441 TB 增至 oneadd 的 2.9878 TB，增加71.31%；不能把两者的时延差全部归因于 softmax 算术。

## 实际内存变化

以下单位为十进制 GB/TB。参考列为已有 LP native 内存报告，使用原始 LD.RED/native O 策略；oneadd 为普通 score load、错误 softmax 数学、固定 O skip。它们不是所有因素严格匹配的因果对照。

| Shape S | 指标 | 历史 native | oneadd / skip | 差异 |
|---:|---|---:|---:|---:|
| 170100 | HBM 字节 | 14.1669 GB | 16.2450 GB | +14.67% |
| 170100 | L2 字节 | 1.217071 TB | 1.209585 TB | −0.615% |
| 170100 | L2 sector hit rate | 97.51% | 97.40% | −0.11个百分点 |
| 510300 | HBM 字节 | 1.744122 TB | 2.987815 TB | +71.31% |
| 510300 | L2 字节 | 12.592378 TB | 13.380169 TB | +6.256% |
| 510300 | L2 sector hit rate | 74.49% | 61.34% | −13.15个百分点 |

oneadd 这两次 traffic 捕获的 NCU 主核时长分别为236.979552 ms、2437.352448 ms，按同次 DRAM bytes/time 计算为0.06855 TB/s、1.22584 TB/s。这是 NCU replay 诊断速率，不替代另外测得的 NSYS 最优时延，也不代表稳定峰值利用率。

## 完全相同与未完全相同的工作量

| 指标 | S170100 两边完全相同 | S510300 两边完全相同 |
|---|---:|---:|
| TMA executed / requests | 141,832,236 | 1,273,289,676 |
| TMA global load bytes | 1,195,493,376,000 | 10,748,656,680,960 |
| TMA global store bytes | 3,483,648,000 | 10,450,944,000 |
| SMEM UTCCP wavefronts | 1,131,244,800 | 10,176,099,840 |
| SMEM MMA matrix A wavefronts | 9,049,958,400 | 81,408,798,720 |
| SMEM MMA matrix B / 1CTA wavefronts | 18,099,916,800 | 162,817,597,440 |

LSU SMEM wavefronts 并非完全相同：read 在两 shape 分别增加10.76%、7.84%，write 分别减少2.03%、2.37%。不能声称“全部 SMEM 计数完全相同”。这些 wavefront 数量也不能直接相加为互斥 service cycles。

## 采样与身份验证

四组原始 labels 均为 `NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_PROFILED_PROCESS` 和 `CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES`，原 eligibility 均为 true。配置均为2032 MHz / 3996 MHz / 1100 W；运行频率有变化，不能据此推断其他人修改了时钟。

| 捕获 | process 样本数 | 最大采样间隔 s | replay passes | cycles/time 平均 SM MHz |
|---|---:|---:|---:|---:|
| traffic S170100 | 122 | 0.220369 | 3 | 1715.42 |
| smem S170100 | 127 | 0.189827 | 4 | 1719.54 |
| traffic S510300 | 437 | 0.187799 | 3 | 1493.78 |
| smem S510300 | 462 | 0.188489 | 4 | 1497.94 |

这些标签只覆盖整个被测进程的离散采样，包括初始化、预热、replay 和输出，不证明所选 kernel 的独占。历史 native 的两组 S170100 仍保留 `PROCESS_ACTIVITY_OBSERVATION_UNKNOWN`；S510300 两组保留 `NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES`，未升级任何旧标签。

实际所选 oneadd skip 函数 SHA256：`3d53bbbff2373e4d169d20e0ff2cf116ef2ac390bf1342e1d5d64ee18a3f2193`；cubin SHA256：`096fe0eaf61bcd4c98082a60a9bee5dcb84f392ec25f9edce421acd80f88f950`。四个 NCU report 内该完整函数机器字均恰好出现一次，重新导出的全部 SASS 指令与所选文件一致。当前 shape 选中 host 对象里提取的完整 cubin 也逐字节匹配。

## 原始证据归档

完整归档 `lp_oneadd_memory_four_independent_v1.tar.gz` 包含四个原始结果目录、CPU 再导出的证据、四个历史 native 参考快照及原始文件 SHA 清单，共119个文件。

归档 SHA256：`681d013eb552114fa31e08af3f1232ff283a98c291bf31aa243d60fd8f742e68`。

`lp_oneadd_memory_independent_audit_v2/summary.json` 保存所有完整 labels、原始 observation、逐项差值和身份验证；`original_source_file_hashes.json` 记录四个新捕获的每个原始文件。第一次审计仅因内存中的 tuple 与 JSON list 类型比较不同而停止，其输出目录保留；v2 在 JSON 规范化后逐字段精确一致，不涉及原数据改写。
