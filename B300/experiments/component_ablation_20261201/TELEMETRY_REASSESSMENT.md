# 末尾空闲记录的独立复核

原监控程序要求pmon输出含列名。部分进程结束时，pmon返回单行 `GPU 0 + 11个“-”`，没有列名，旧程序因此标成UNKNOWN。独立脚本 `telemetry_reassessment.py` 只识别这个精确格式，并额外要求：它是唯一且最后一个缺列名样本；pmon返回0、stderr为空；全局GPU利用率严格0；所有foreign列表为空；apps为空或仅包含已追踪owned PID的`[No data]`记录。其他情况一律不放宽。

20个CPU fixture覆盖非零利用率、错误返回、额外行、字段数错误、GPU编号错误、foreign进程、未知ownership等拒绝情况。原monitor、telemetry、result和验证门未修改。报告保存旧UNKNOWN及旧eligibility，并对所有输入计算前后SHA确认相同；新结果只是独立复核标签，不覆盖旧结果。

|记录|独立复核|末尾query晚于最后计时kernel的保守时间差|
|---|---|---:|
|probe170100 v2 / 0_off|严格空闲行规则通过|≥3.419277344秒|
|probe170100 v2 / 1_probe|严格空闲行规则通过|≥3.428635399秒|
|probe170100 v2 / 3_off|严格空闲行规则通过|≥3.466170715秒|
|guard execute510300 v1 counter|严格空闲行规则通过|无NSYS对齐证据，不判定与计时先后|
|guard skip510300 v1 counter|拒绝提升，保留UNKNOWN|该行全局利用率为1%，不满足严格0条件|

三个probe报告使用Nsight Systems的`--ts-normalize=true`离线导出新SQLite，逐kernel核对归一化时间与原相对时间加`utcEpochNs`完全一致。该选项将时间转换到UTC Unix时间基准，[NVIDIA文档](https://docs.nvidia.com/nsight-systems/UserGuide/index.html)说明此行为。遥测的wall time在query单调时钟区间内，以整个query时长作为误差余量，并确认所有样本wall/monotonic偏移区间有交集。没有直接把NSYS相对时间与Python monotonic时间相加。

即使额外给pmon最近1秒采样留余量，这三条query仍晚约2.42–2.47秒。但pmon硬件采样窗口未独立证明，因此报告只证明这些query发生在计时kernel之后，不声称精确重建pmon覆盖区间。

三个probe可重现旧whole-process边界后重新评估。guard未保存精确process边界，独立复核采用整份监控session（含启动前空闲观察），明确为更宽范围，不假造原计时边界。

新标签仅表示“这些已保存样本中没有观察到foreign活动”，仍不能证明GPU独占、采样间隙无其他工作或完全无干扰性能。所有计时值和旧判定均保留在原文件中。完整证据位于 `telemetry_reassessment_v1/report.json`，归一化SQLite已保存并在本地核验SHA。
