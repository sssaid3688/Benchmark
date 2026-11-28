# ready=0模型：资源窗口闭包复核

本次只有CPU侧计算，没有启动新的GPU实验，没有新增硬件参数，也没有修改FA或消融性能数据。

从已纠错的两轮模型继续。第三轮新增98条约束，最多加强单个窗口4 cycles；第四轮没有新增约束。两轮的精确最大环比均为2197/3，即732.333333 cycles/KV，仍低于发射工作量下界786。

独立复核没有调用原约束生成器的`strongest_corner`算法，而是用二维加权后缀直方图枚举全部release/completion阈值组合。100组随机穷举自测通过，随后检查全部35192个窗口，资源窗口计数为`{"alu": 31978, "fp32": 31377, "issue": 35132, "packed_max_shared": 32012, "xu": 30976}`。最大超出量为0。最大环证书及覆盖全部边的整数势函数也通过核验。

因此，当前131个锚点、三层展开、现有资源参数下的闭包已达固定点。它不等价于所有可能窗口都已覆盖，更不代表一个可实现的完整硬件调度。不能继续重复同一闭包期待得到贴近FA实测的周期。

当前结果保持不变：下界786 cycles/KV，同频dense FP8峰值比例上限512/786=65.139949%，标称4.5 PFLOPS归一化上限2.931297710 PFLOPS。长序列实测占该标称口径上限58.56%–59.65%；不是严格同频利用率。

ready-check=61仍撤回；未知延迟放松为0不是硬件零延迟。38-cycle候选的128-check留出失败仍然保留。实际最大瓶颈尚未确认，下一步应独立分离原生单检查等待或混合调度成本；设计记录见[READY_SINGLE_CHECK_NEXT.md](READY_SINGLE_CHECK_NEXT.md)。

## 复核记录

- 扩展：`extend_ready_relaxed_closure.py`，第三、四轮证明及`pipeline_ready_relaxed_extension_summary.json`。
- 独立验证：`audit_ready_relaxed_fixed_point.py`及`pipeline_ready_relaxed_fixed_point_audit.json`。
- 原始归档：`ready_relaxed_closure_raw.zip`，SHA256 `27d636c25085361f49c3695e616edf5f25ee535da2c39ab35127de2b1774e058`；全部条目验证后才更新当前报告。
- 旧两轮证明及原始性能文件未变。当前入口`ceiling_comparison.py`在读取FA性能数据前完成理论模型构建和证明文件验证。

该结果完善了模型的数学验证，尚未完成用户要求的完整最大瓶颈识别。
