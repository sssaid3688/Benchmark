"""Replace chronological notes with current accepted results; preserve old text exactly."""
from pathlib import Path
import hashlib, json
p = Path(__file__).resolve().parent
f = p/'THEORETICAL_CEILING.md'
history = p/'THEORETICAL_CEILING_HISTORY_20261128.md'
assert not history.exists()
old = f.read_bytes()
history.write_bytes(old)
a = json.loads((p/'ceiling_comparison.json').read_text())
m = a['model']
assert m['conditional_combined_bound_cycles'] == 2410/3
assert m['measured_fa_inputs_used_for_model'] is False
rows = '\n'.join(f"|{r['h']}|{r['s']}|{r['observed_pflops']:.6f}|{r['fraction_of_nominal_dense_peak']:.2%}|{r['ratio_to_nominal_normalized_bound']:.2%}|" for r in a['main_performance_comparison'])
text = r'''# B300 MXFP8 FA：当前理论模型与消融结果

更新：2026-11-28。**LD.RED 消融已经完成；完整最大瓶颈尚未确认。** 当前独立证据能推出的最强条件下界是 **803.333 cycles/稳态 KV tile**，相应上限为同频稠密 FP8 峰值的 **63.7344%**。这不是把 FA 实测时间换成 cycles，也不是已证明可以达到的最小周期。

## 1. 用户优先要求的 LD.RED 消融

A：两条 `LD.RED x32`；B：两条普通 load x32，再显式计算相同的 max。A/B 保持读取粒度一致。额外的单条 x64 对照另列在详细报告，不混入此项归因。

| Shape (B,H,S,D) | 使用 LD.RED，ms | 普通 load＋max，ms | LD.RED 加速比例（B/A−1） |
|---|---:|---:|---:|
|(1,16,8192,128)|0.367202|0.371970|1.298%|
|(1,16,16384,128)|1.371431|1.390663|1.402%|
|(1,16,170100,128)|136.045552|137.710563|1.224%|
|(1,16,510300,128)|1219.929163|1227.090615|0.587%|
|(1,40,170100,128)|341.082352|344.844759|1.103%|
|(1,40,510300,128)|3106.815908|3123.675218|0.543%|

每轮预热 10 次、测量 10 次，前后反序各一轮，取主 GPU kernel 所有有效样本中的最优值。使用 GPU trace 的单 kernel 时长，主机循环、启动等待不计入。21 项 golden 检查覆盖非对齐长度，各变体 O/LSE digest 一致；长序列只做输出一致性检查，没有把超大 golden 说成已通过。详细机器码、正确性、计时和全部样本见 [ABLATION_RESULTS.md](ABLATION_RESULTS.md)。

## 2. 理论统计单位与独立输入

范围：原生 A 的 ResidualMask 模板，B=1、等头数、D=128、2-SM，未触发 mask 的稳态主循环。cluster tile 为 M=256、N=128；平均每 SM 的 QK＋PV 工作量为

\[
F=4\\times128\\times128\\times128=8,388,608\\ \text{FLOP/KV}.
\]

按每 SM 每 cycle 16,384 稠密 FP8 FLOP，Tensor Core 需求为 `8,388,608/16,384 = 512 cycles`，其中 QK/PV 各 256。512 也由独立 SS/TS 混合流及 scale-copy 对照验证，没有从 FA 运行时间反推。

参考 FAG 的工作量÷资源吞吐方法，再加入原生 SASS 顺序、scoreboard、S/P 双缓冲、O 单缓冲、max 交接和跨角色反馈。独立小实验提供带适用前提的延迟/吞吐；未建立的等待采取乐观放松。对齐 S=8192/16384 使用另一 NoMask 模板，下列逐指令模型尚未推广到它。

| 已建立的约束 | cycles/KV | 含义 |
|---|---:|---|
| FP8 Tensor Core 服务 | 512 | QK＋PV 的执行资源需求 |
| score 主体 EX2 服务 | 416 | 26/32 score 使用 EX2，另 6/32 使用多项式；不含整个 softmax |
| MMA 控制串行循环 | 767；含前向分支迁移假设为 772 | 原生编码间隔＋独立 ready/read 等待约束 |
| softmax 因果 phase 窗口 | 779 | 两组 softmax 及相互反馈的条件下界 |
| 最忙 scheduler 指令工作量 | 786 | 284＋273＋23＋206，条件是模 4 分组共享、每 cycle 最多一条 warp 指令 |
| 依赖＋共享资源窗口联合约束 | **2410/3 = 803.333** | 当前最强；不是上述各项相加 |

最后一行的关键约束为：MMA `0x2820(k)` 到 `0x3500(k+2)` 至少 2398 cycles；后续 `3500→3510→3520→2820` 再需 1＋1＋10，形成跨 3 个 KV 的 `2410/3` 界。2398 来自因果释放、资源工作量与完成边界的联合约束，不是实测区间。

47,689 条约束逐条独立复核；选定的 131 个锚点、35,192 个窗口下，闭包已收敛。**这个固定点只证明所选放松模型的结果，不证明真实硬件最优周期。** 详见 [PIPELINE_RESOURCE_WINDOWS.md](PIPELINE_RESOURCE_WINDOWS.md)。

## 3. 算力上限与实测占比

\[
T\\ge803.333,\\quad\\eta_{dense}\\le512/T=63.7344\%,
\qquad P_{upper}(f)=148\\times8,388,608\\times f/T.
\]

| 峰值/频率口径 | 条件上限 |
|---|---:|
| 按标称 4.5 PFLOPS dense 等比例归一化 | **2.868050 PFLOPS** |
| 148 SM、2032 MHz，同频指令峰值计算 | **3.140361 PFLOPS** |

两种口径不同；9 PFLOPS sparse 不是本次分母。主测试实际频率会变化，下面的标称归一化比值不等于严格同频利用率。

| H | S | 实测 PFLOPS | /标称 dense 4.5 PF | /标称口径条件上限 2.868050 PF |
|---:|---:|---:|---:|---:|
__ROWS__

另有独立 NCU 基础频率交叉检查：H16/S170100 的最优性能为 1.049021 PFLOPS，有效样本频率范围 1079.99–1083.79 MHz，对应上述条件上限为 1.669071–1.674953 PFLOPS，占比 **62.63%–62.85%**。没有拼接不同样本的最优时长与最优 cycles。

所以目前证据**不能支持“性能已经很接近完整理论极限”**，也不能把剩余约 37% 解释为可优化空间：模型省略的实际等待可能占据该差距。实测数据只在理论模型构造完成后用于这一节的比较。唯一数值入口是 `ceiling_comparison.json`。

## 4. 当前能判断的瓶颈与未完成部分

当前最强已建立约束来自**指令发射、共享执行资源和流水反馈的联合限制**，高于单独的 Tensor Core 或 EX2 服务需求。这支持进一步研究串行链与资源竞争，但不能将其称为已识别的实际最大瓶颈。

近期受控实验限制了几个可能的解释：

- LD.RED 的端到端收益只有 0.54%–1.40%；不能将孤立 max 指令节省的周期直接加到主 kernel。
- 只清除原生 steady softmax 27 个 FFMA2 reuse 位，时延增加约 0.5%；独立算术探针的大幅 reuse/yield 差异不能直接移植为 FA 固定开销。见 [NATIVE_REUSE_TRANSFER.md](NATIVE_REUSE_TRANSFER.md)。
- 保持全部时钟和目标位置不变，非时钟常数 writer 的 yield 对照没有复现旧时钟探针的 97-cycle 差异。234 配置、4680 次完整输出核验通过，未产生新 FA 周期参数。见 [SCHEDULER_WRITER_CONTROLS.md](SCHEDULER_WRITER_CONTROLS.md)。

仍未建立可迁移的原生寄存器读取/仲裁模型，部分多 warp、跨 CTA 的完整交接和 TMA 数据完成等待仍是放松项。NCU 的 stall 样本可用于定位候选区域，不能当作某条串行链的延迟。候选模拟器必须先通过独立留出实验；不能按接近 FA 实测的程度选模型。

## 5. 复核与历史

当前数值：`ceiling_comparison.py/json`；原生路径：`issue_resource_bound.py/json`、`pipeline_cycle_bound.py`；证明：`pipeline_resource_window_certificate.json`、`pipeline_closure_fixed_point_audit.json`；全部原始实验及散列见对应报告和归档。

之前按时间追加的说明完整保存在 [THEORETICAL_CEILING_HISTORY_20261128.md](THEORETICAL_CEILING_HISTORY_20261128.md)。其中 786 等旧值、已结束任务的等待状态仅是历史，不覆盖本报告。主目标仍在进行，完整最大瓶颈和紧上限尚未证明。
'''.replace('__ROWS__',rows)
# Keep TeX text literal; the generated document is a presentation of existing JSON only.
text=text.replace('\\\\','\\')
f.write_text(text,encoding='utf-8',newline='\n')
record=dict(history_sha256=hashlib.sha256(old).hexdigest(),
            source_json_sha256=hashlib.sha256((p/'ceiling_comparison.json').read_bytes()).hexdigest(),
            model_values_changed=False,main_report_sha256=hashlib.sha256(f.read_bytes()).hexdigest())
(p/'theoretical_report_refresh.json').write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps(record))
