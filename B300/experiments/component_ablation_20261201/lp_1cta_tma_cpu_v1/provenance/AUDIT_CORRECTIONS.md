# 首个 NCU 捕获的后处理修正

counter_ss_s4_tma_p1_v1 的 GPU 执行、逐元素 golden 和 3-pass NCU 捕获成功。初版后处理错误地断言硬件 TMA read byte 必须等于源码逻辑载荷，观测 2638217216B 而模型为2560622592B，触发断言。按151552个CTA-group归一后分别为17408和16896B。未重跑或覆盖该GPU采样。

保留 counter_initial.py。后处理现分别记录 logical_tma_payload_bytes 与 raw_tma_read_bytes，不把二者自动当作相等；MMA、SF wavefront、TMA指令及launch资源的严格计数门仍保留。随后修正NCU raw CSV的schema解析：当前版本输出宽表、Kernel Name含数值模板参数0/1，而不是长表Metric Name列或布尔文字。修正仅影响CPU解析，仍使用同一个原始报告。

通过 --audit-existing 重新审核原报告，依据run.log中的完整原命令、原进程观察和报告内的实际完整函数绑定身份。结果同时保存初版capture driver SHA和当前postprocessor SHA。读取量差异另由host SF tensor-map布局对照校准，不能仅凭比值声称某条硬件sector规则已被证实。
