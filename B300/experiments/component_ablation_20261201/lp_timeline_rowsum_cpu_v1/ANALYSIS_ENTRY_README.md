# 独立 row_sum 探针统计入口

`analyze_captures.py` 只读取完成的 capture 文件、调用原 v2 decoder 并写入新的输出目录；不启动 GPU，不修改 runner、decoder、gate、monitor 或已有结果。

命令示例（Linux 根目录替换为实际 P）：

```bash
python3 P/lp_timeline_rowsum_cpu_v1/analyze_captures.py \
  --input P/lp_timeline_rowsum_s170100_v1 \
  --input P/lp_timeline_rowsum_s510300_v1 \
  --output P/lp_timeline_rowsum_cpu_v1/analysis_v1
```

每个 input 应包含完整且数量相等的 `off_keep / probe_keep / probe_freeze / off_freeze`，目录以运行序号开头。支持重复四臂或 ABBA 顺序，按每臂出现次序配对；不完整或不平衡时失败，不暗中丢弃任何臂。

输出：`analysis.json` 保留所有原监控标签、原 eligibility、完整80int probe、每步及每窗口 R/W/T、同位置 keep/freeze 差分，以及每个 sum 模式的 off/probe 扰动；`step_intervals.csv` 保存逐步数值；`RESULTS.md` 为简短表格。

- **R = t3−t2**：P 发布到 row_sum 完成/empty wait 之前。
- **W = t4−t3**：empty wait 区间。
- **T = t4−t2 = R+W**。
- 每个 early/late 窗口各8个位置；统计包含原值、mean、median、min、max。
- 差值统一为 freeze−keep，并逐位置验证 ΔR+ΔW=ΔT。
- probe 属于**最后一次**捕获；最优主核时延另列，不能自动与该 probe 配对。
- off/probe 扰动按 keep/freeze 分别报告，保留最优值和最后值两种比较，不当作可直接扣除的统一探针开销。
- freeze 同时影响两组 softmax，而只观察 softmax0；W/T 的变化可能包含另一组和流水相互作用。静态 NOP 仍保留原控制与排程。freeze 是错误归一化诊断，不是正确 FA。

入口核对原文件 SHA、完整 decoder SHA、capture 次数、shape/mode、原始80int schema与事件顺序；拒绝所有不匹配。分析结束后再次核对原文件未改变。
