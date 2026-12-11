# row_sum 三个 UNKNOWN 的补充时间顺序复核

此为原始分析之后的独立补充，不修改原状态、eligibility、图表、性能样本或证据归档。

三个原始 UNKNOWN 都只有最后一次 pmon 查询出现严格匹配的无表头 `GPU0 + 11 个横线` 空结果，返回码 0、stderr 为空，同时全卡利用率 0、foreign 集合为空，退出中的自有进程为 `[No data]`。这不是外部 GPU 活动的证据。

独立复核将 NSYS `--ts-normalize=true` 的 kernel 时间与 session epoch 偏移交叉校验，证明这些查询的最早可能起点均在末个被测主 kernel 之后：

| 原批次 | 原始标签 | 查询最早起点晚于末核结束 |
|---|---|---:|
| S170100 / off_keep | UNKNOWN；eligible=false | ≥3.618472392 s |
| S510300 / probe_keep | UNKNOWN；eligible=false | ≥3.613286523 s |
| S510300 / off_freeze | UNKNOWN；eligible=false | ≥3.639670412 s |

因此仅新增说明标签 `FINAL_HEADERLESS_EMPTY_OBSERVATION_PROVEN_AFTER_CAPTURE`。**没有重标为 clean 或独占**；它证明的是此次异常查询的发生顺序，不证明采样之外不存在任何活动。报告中额外减去 1 s 的 pmon 回看量只是保守说明，不是已证明的硬件采样边界。

这项补充排除了“该尾部空查询发生在正式主 kernel 内”的解释，但不会消除独立 launch 的变化，也不会让 long early 的反方向 R/W/T 变化自动变成同一个因果结论。

原始输入 SHA 前后相同。完整复核与规范化 SQLite 位于 [独立复核目录](../lp_timeline_rowsum_monitor_review_v1/)；主要机器可读证据为 [strict_postcapture_review.json](../lp_timeline_rowsum_monitor_review_v1/strict_postcapture_review.json) 和 [report.json](../lp_timeline_rowsum_monitor_review_v1/report.json)。本补充仅 CPU，未重跑 GPU。
