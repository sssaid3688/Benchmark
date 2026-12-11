# LP-FA4：固定 O 策略的 row_sum 消融

当前阶段仅完成真实机器码审计与独立 cubin 准备，尚未声称消融性能或精度通过。原始 LP forward 和现有 O-guard 运行器没有改动。

## 修改边界

使用 `mxfp8_broadcast_b1` 在 B300 实际运行并由 NCU 保存的完整 CUDA ELF。原始 cubin SHA256 为 `1fa1d5c2e94186237a40fe87f438dc0cc5d409871be87ed132bc046ec3ef4145`，完整主函数字节 SHA256 为 `53669f419badbb2cda14d2b69a4c503b7a531083a3596abd4a33af624b5b44d2`。相同 cubin 已由 q8193 的当前形状 AOT 对象导出，并完成未改动 AOT 重载的逐字节输出一致验证。

| 项目 | 实际 SASS | 处理 |
|---|---|---|
| 首个 KV tile 的 sum | 63 条 FADD2，随后 `0xa4a0: FADD R147,R12,R13` | 完整保留，给每个有效 Q 行有限、正的初值 |
| 稳态归约 | `0xadb0..0xbc40` 的64条 FADD2 | freeze 变体替换为 NOP |
| 旧 sum 乘 acc_scale | `0xba80: FMUL R148,R152,R147` | 替换为 NOP |
| 稳态更新 carried sum | `0xbc50: FADD R147,R102,R103` | 替换为 NOP，使 R147 保留首轮值 |
| 最终 sum 发布 | `0xbcd0: STS [R2+0x13c],R147` | 保留，后续最终 O 归一化仍执行 |
| O correction | Q0 `0xc7b0`、Q1 `0xcd90` 两个 guard | 分别沿用 native、全skip、全execute已审计策略 |

因此 freeze 有66个算术目标，不是只删除64条 FADD2。若只删64条，`0xbc50` 仍会把 R147 写成两个残留 exp 值相加，不能称为冻结首轮 sum。`0xba20: MOV R149,UR19` 保留，UR19 在 `0x7d60` 初始化为零，整个 softmax role 中没有再写入。

freeze 会改变最终归一化，属于诊断消融，不是正确 FA 实现。有效行首轮至少有一个有效 K；在有限 score 的前提下，首次最大值对应的 exp2 值为256（当前 forward 固定 P scale、max_offset=8），初始 sum 为正。仍须实测全部输出有限，不能以这个源码条件代替运行验证。

## 防止连带删减

这次修改发生在已编译的真实 cubin 中，不重新编译源码。六个变体 `keep/freeze × native/skip/execute` 都保留48条静态 UTCQMMA、42条静态 LDTM、全部 TMA、P转换/写入、barrier/fence、循环和 persistent 调度字节。每个 freeze 仅相对自己 O 策略的 parent 修改66条指令；所有其他指令字节逐一相同，cuobjdump 全函数反汇编与预期逐项一致，资源报告逐字节相同。

所有目标 `rdbar=wrbar=7`。NOP 使用同一真实 cubin 内的普通 NOP 编码，保留原指令的 stall、yield、wait_mask、读写 dependency barrier 字段；特别是 `0xadb0` 的 wait_mask=8 仍保留，不能移除它等待前序生产者的作用。P、MMA、TMA 不存在被编译器 DCE 删除的机会。

这也限制了性能结论：保留原调度与 NOP 发射槽会保留部分等待/发射成本，测到的是原调度下去掉目标算术的影响，不能直接称为完全重新优化后 row_sum 的全部可节省时间。

## 寄存器与控制流证明

`audit_lp_rowsum_cpu.py` 只适用于上述完整函数 SHA，不能当成通用 SASS 分析器。它覆盖 packed F32x2 的两个寄存器、LD.RED 的32个数据输出加1个最大值输出，以及 STTM.x8 的8个输入寄存器。

对修改前后差异做两轮传播，循环末固定点均为 R102–107、R147–149。稳态所有未改指令均不消费这些差异；P pack 对 R148 的最后一次读取在 `0xba70`，早于作为 row_sum 目标的 `0xba80`。因此 acc_scale、row_max、完整 P、P发布和 O correction guard 输入不变。最终只有 `0xbcd0` 把有意冻结的 R147 发布到 sum 共享槽。

审计另外覆盖5组真实慢等待分支：`f7c0→7ef0`、`f820→7f50`、`f8e0→a520`、`f940→bc70`、`f9a0→bf00`。它们不接触差异寄存器。跨 persistent work tile 的入口分支和 barrier diamond 已列入精确检查；下一个逻辑 work tile 的普通 LDTM 与 mask定义在首次消费前覆盖全部相关暂存寄存器。

两个 Q stage 的 softmax warp 复用这段指令，因此这64条静态 FADD2 同时覆盖两个 stage 的稳态路径，不能再乘成“两份静态64”。动态执行次数另按逻辑 work tile、KV迭代和实际warp计数。

## 保存与后续运行门

纯 CPU 成果位于 `lp_rowsum_patch_cpu_v1/`：`manifest.json`、`rowsum_dfa.json`、六份 cubin 和对应完整 SASS。清单 SHA256：`c44ab0c1785221278620ab93db8407c6381e384376926ba2b6215b28b8439493`。独立审查已确认目标、寄存器隐式宽度、慢等待路径与 NOP dependency 保留；未启动 GPU。

下一步每个策略使用独立进程：q8193 smoke，随后普通 NCU 实际加载字节与选中 kernel SASS 双重核验，然后两个 H40 大形状各预热10次、正式2次 NSYS 主核测量。每个形状都重新导出当前形状的 host AOT 对象，必须包含完整原始 cubin 才能替换成目标载荷；不跨形状盲用旧 launcher。全skip、全execute各自比较 keep/freeze，排除 O correction 执行比例改变的影响。原 FA 的精度门只证明 baseline；freeze 必须有自己的有限性、重复摘要和机器码身份门。
