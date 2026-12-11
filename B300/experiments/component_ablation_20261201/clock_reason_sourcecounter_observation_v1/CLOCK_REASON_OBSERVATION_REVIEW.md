# 当前 sourcecounter 频率限制原因观测

本次独立只读采样在最后一组 `oneadd_keep_loads / skip / S510300` 的捕获包络中，直接观测到了 NVIDIA 报告的 **sw_power_cap = Active**。未观测到温度限制原因。本结论仅适用于此次窗口，不能追溯解释先前所有性能结果。

窗口：2026-12-02T00:52:07.506465+08:00 至 2026-12-02T00:54:07.506908+08:00（UTC+8），120 秒、每 0.5 秒一次，共 240 次有效查询。所有查询返回码为 0，原始 stdout/stderr、monotonic 与 Unix 起止时间、sourcecounter 顶层状态及 worker 状态均完整保存在 samples.jsonl。

| 样本范围 | 当时记录的任务状态 | GPU 利用率 | 限制原因 |
|---|---|---|---|
| 0–11，12 次 | oneadd_keep_loads skip S510300，CAPTURE_PENDING | 全部 100% | 全部 sw_power_cap=Active，active mask=0x4 |
| 12–15，4 次 | 相同任务，CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT | 0–1% | active mask=0，未激活功率/温度限制 |
| 16–239，224 次 | 没有记录到运行中的 sourcecounter | 223 次0%，1次1% | 206次 gpu_idle，18次 active mask=0；不归因于 sourcecounter |

捕获包络内 12 次样本的 SM 频率为 1410–1695 MHz，MEM 3996 MHz，功耗 1033.24–1094.29 W，温度55–58°C。应用和默认 graphics clock 均为2032 MHz；应用和默认 memory clock 均为3996 MHz；requested/enforced/default/max power limit 均为1100 W。配置在整个240次采样中保持相同。

这12次样本的 gpu_idle、applications_clocks_setting、hw_slowdown、hw_thermal_slowdown、hw_power_brake_slowdown、sw_thermal_slowdown、sync_boost 均为 Not Active。全部字段保留原文值，本次没有 unsupported/N/A 值。

CAPTURE_PENDING 是 profiler 与 replay 的包络；不能将这12点声称为所选单次 NCU kernel 的精确区间。后续无 sourcecounter 的样本可能包含 idle、probe/golden 或未捕获的短活动，单靠这些遥测不能进一步分类，全部排除出 sourcecounter 机制结论。额外单次进程快照记录当时 GPU apps 为空，但不能倒推其他时段。

原始 JSONL SHA256：`01d81afb9e2c301c8fc22363d8e7fe528262570615c1785a1a412fc8c9b4e1c9`。

文件：samples.jsonl（原始逐点证据）、observation.json（查询规格与时间）、summary.json（原始分组概览）、phase_classified_review.json（按任务状态的最终分类）、supplementary_process_observation.json（独立单点进程快照）。整个任务没有启动 GPU kernel、没有修改任何 clock 或 power 设置。
