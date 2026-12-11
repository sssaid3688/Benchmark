# v2 探针 row_sum 的独立审计

CPU 审计通过了实际 S8193、H40S170100、H40S510300 的 10 份 off/probe SASS。报告在同目录 `independent_audit_v1`；可执行接口为 `audit_probe_rowsum.py` 的 `audit_v2_rowsum(xs)`。审计脚本 SHA256 为 `8093d4a0bb980de478605ea4b69d0883fb0daab8ac62f09d155e9959edd92551`。

probe 稳态 `0xaac0..0xc400` 中只允许移除 64 条 `FADD2`、`0xbf30 FMUL R4, R154, R147`、`0xc350 FADD R147, R4, R5`，共 66 条。首轮的 63 条 FADD2 和 `0xa9c0 FADD R147, R12, R13` 必须保留；最终 `0xc430 STS [R0+0x13c], R147` 故意发布首轮冻结的 sum。

## timer 寄存器复用

- `0xbf10→0xbf50`、`0xc360→0xc380` 的计时数据为 R6/R7。这对寄存器不在移除目标中，每个 store 都由同一 P1 条件下的 CS2R 完整初始化。
- `0xc3c0→0xc3d0` 复用 R4/R5。P1 为真时，CS2R 在所有 row_sum 算术及 phase 操作之后覆盖整对寄存器，再由相同谓词的 store 写出；P1 为假时，两条指令均跳过，不会输出残留 row_sum。
- P1 在 `0xaba0` 由未受影响的 timer index 设置，直到本轮结束及两处等待路径都不再改写。审计同时覆盖 P1 真/假，并在回边合并，允许相邻迭代的 P1 改变。
- 五组实际 CS2R→STG 的源寄存器对、地址寄存器对都已检查。R150/R151 计时地址不依赖任何删除目标。

## 其他消费者和回边

被删除算术的结果不流入 P、acc_scale、row_max、O 策略、计时地址或同步条件。稳态两处等待均检查进入/绕过与任意重复回边。退出后 R4 先被覆盖；唯一允许的差异消费者是最终 row_sum store。下一个 persistent work tile 会在任何使用前重新覆盖 R102..R107、R147；前缀分支不会绕过这些定义。

off 产物委托原先已经绑定完整函数 SHA 的独立审计；probe 对三种实际函数 SHA 分别绑定，拒绝任何未审查字节。三种 probe 的目标 PC、数据流和 timer 点相同，函数差异仅来自 shape 常量。

补丁构建器仍须独立验证所有非目标字节、原控制位和资源完全不变；运行时仍需 finite/repeat、keep 的 golden 及 off/probe 同数学分支输出相等检查。本审计不生成补丁、不运行 GPU，不把冻结归一化分支当作正确 FA。

已只读复核独立 `run_rowsum_probe.py`：保留 fresh shape 全 cubin 比对、局部 host 对象替换、四臂独立 smoke、10 次预热外置，globaltimer 探针禁止使用 NCU。未发现明显执行阻断。
