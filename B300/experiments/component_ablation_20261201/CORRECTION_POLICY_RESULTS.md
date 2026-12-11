# row_sum × O correction 执行策略对照

2026-12-01，B300，基线 b6f51a5df，native LD.RED32/MUFU split，B=1/H=16/D=128、非因果。每臂预热 10 次，正向和反向各 10 个正式样本，使用 NSYS GPU 主 kernel 时长，保留全部样本。无外部 GPU 进程干扰。

## 结论

固定 O correction 为全部跳过或全部执行后，关闭 row_sum 的 35 条累加指令仍有约 6% 的吞吐收益。原条件分支下的收益不能全部归因于 O correction 跳过率升高。不同策略下收益略有差异，符合阶段重叠和瓶颈迁移；不能把它们当作可直接相加的独立组件耗时。

| S | O correction 策略 | row_sum 保留最优 ms | row_sum 关闭最优 ms | 时延下降 | 吞吐提升 | 中位数吞吐提升 |
|---:|---|---:|---:|---:|---:|---:|
| 8193 | 原条件 | 0.415395 | 0.390978 | 5.878% | 6.245% | 6.215% |
| 8193 | 全跳过 | 0.376130 | 0.353570 | 5.998% | 6.381% | 6.405% |
| 8193 | 全执行 | 0.422019 | 0.398402 | 5.596% | 5.928% | 5.999% |
| 170100 | 原条件 | 135.771507 | 127.572350 | 6.039% | 6.427% | 6.104% |
| 170100 | 全跳过 | 129.381301 | 121.249866 | 6.285% | 6.706% | 7.044% |
| 170100 | 全执行 | 145.601093 | 137.575001 | 5.512% | 5.834% | 5.780% |

时延下降 = 1 − off/on；吞吐提升 = on/off − 1。最优值各取该臂 20 个正式样本的最小值；中位数独立计算。

## 保留与改变

- row_sum off：仅将原生 ResidualMask 稳态 softmax 的 35 条 bare FADD2 换为 NOP。保留软件 exp 的 FADD2.FTZ/.RM、最终 scalar reduction、rescale、masked tail、访存和同步。所有 PC、非目标机器码、调度字段、资源配额不变。NOP 仍占 issue 槽，故不是完整删除和重排后的理论上限。
- O 策略：仅改 PC 0x7d60 的分支 predicate。全跳过用 PT，全执行用 !PT。每个版本只改变该指令的一个字节；保留 guard 前的 O wait 和共同 release。body 内 8 次 LDTM.x16、64 次 FMUL2、8 次 STTM.x16 依策略执行。
- 全执行并保留 row_sum 的版本，在 S=129 和 8193 上 O/LSE 均通过 golden，摘要与 native 逐位一致。原本无需修正时执行乘 1。
- 删除 row_sum 或强制跳过修正会改变数学结果，只是诊断程序，不能作为正确 attention 实现交付。
- 六臂的 NCU 普通指标报告均唯一包含该臂完整原生函数机器码；其他五臂不存在。未使用 SourceCounters。六臂 launch 属性相同：512 threads、128 static registers、179632 bytes dynamic SMEM。

## 可追溯证据

同目录 `corr_policy_static_audit.json` 保存所有目标指令、SHA、完整字节差异约束；`corr_policy_runs.json` 保存 golden、机器码核验和所有时间样本；`corr_policy_summary.json` 保存上述计算值；`corr_policy_complete.json` 表明 34 个记录已完成。原始 NSYS/NCU/telemetry 位于远端同名实验目录，待最终归档。

这组实验排除了“收益全部来自 correction 执行率变化”，未测出原条件下每个 warp 的精确跳过率，也不把 row_sum 约 6% 的收益解释为整个 softmax 只占 6%。其余 exp、row_max、P 转换、native MMA 流水实验继续进行。
