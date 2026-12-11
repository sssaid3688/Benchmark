# 本轮长 shape 的时钟限制观测

只读采样时间：2026-12-02T06:18:47.784190+08:00 至 2026-12-02T06:22:00.784685+08:00，共 386 次查询；仅使用同次 counter worker 状态为 CAPTURE_PENDING 且进程记录为 RUNNING_OWN_CAPTURE 的点。其余 285 点不进入捕获窗口的机制结论。

| NCU case | 有效点数 | SM MHz 范围 | 功耗 W 范围 | sw_power_cap Active 点数 |
|---|---:|---|---|---:|
| counters_control_execute_510300_v1 | 31 | [1657.0, 2032.0] | [704.89, 1104.86] | 29 |
| counters_control_skip_510300_v1 | 14 | [1447.0, 1605.0] | [1017.49, 1102.55] | 14 |
| counters_score_mov_execute_510300_v1 | 30 | [1477.0, 2032.0] | [700.96, 1103.57] | 29 |
| counters_score_mov_skip_510300_v1 | 26 | [1320.0, 2032.0] | [716.2, 1100.53] | 25 |

Active 表示 NVIDIA 在该采样点报告软件功耗限制；不能仅由功耗接近上限推断。每个原始限制原因、配置和样本索引均保存在 classified.json，缺失值不会自动当成未限制。

CAPTURE_PENDING 包含 profiler/replay 包络，并非精确单次 kernel 起止。该证据仅解释本轮 NCU 包络内出现的限制事件，不可直接归属于所选 NCU launch，更不能倒推此前 NSYS 最小时延的降频原因或算出其百分比贡献。监控没有修改 clock/power，没有启动 GPU 计算；它开始于 NSYS 性能采集完成之后。

原始 JSONL SHA256：`9cb8c1b50d4b165d26e9bf7f4645aa24f7d6ee2042921356b10151993c05e205`。
