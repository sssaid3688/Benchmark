"""Regenerate the current report from the ready-relaxed model and existing data."""
from pathlib import Path
import json
p=Path(__file__).resolve().parent
d=json.loads((p/'ceiling_comparison.json').read_text());m=d['model'];s=json.loads((p/'pipeline_ready_relaxed_summary.json').read_text())
assert m['ready_check_cycles_used']==0 and m['conditional_combined_bound_cycles']==786
assert s['selected_graph_exact']=='2197/3' and not s['previous_resource_cuts_reused']
rows='\n'.join(f"|{r['h']}|{r['s']}|{r['observed_pflops']:.6f}|{100*r['fraction_of_nominal_dense_peak']:.2f}%|{100*r['ratio_to_nominal_normalized_bound']:.2f}%|" for r in d['main_performance_comparison'])
base=d['base_clock_diagnostic'];lo,hi=base['ratio_range']
text=f'''# B300 MXFP8 FA：当前理论模型与消融结果

更新：2026-11-28，ready-check 校准纠错后。**LD.RED 消融完成；实际最大瓶颈仍未确认。** 当前已建立的条件下界为 **786 cycles/稳态 KV tile**，对应同频稠密 FP8 峰值的 **{100*m['same_clock_dense_peak_fraction_at_most']:.4f}%**。它是乐观上限计算，不是完整 FA 的实测 cycles 或已证明可达到的最优周期。

## 1. 本次必须更正的结论

此前的 803.333 cycles/KV、标称口径 2.868050 PFLOPS 依赖 ready-check=61。复核发现旧探针每步包含 TRYWAIT、带谓词的 NANOSLEEP 和第二次 PHASECHK，61 不能作为原生单条检查的独立延迟，因此撤回这组数值。

新模式对照及展开长度留出共 1690 次启动，完整输出均通过。38-cycle 候选能解释部分独立流，但128-check 留出未通过预设容差，没有将其写入 FA。当前将未知 ready-check 额外延迟放松为零，从原生指令重新计算；旧61推导出的资源边一条也没有复用。详见 [READY_CHECK_RECALIBRATION.md](READY_CHECK_RECALIBRATION.md)。

零是乐观放松，不是测得的硬件延迟。旧报告和 JSON 保留用于复核；涉及61的 controller/phase/loader/window 数值不作为当前证据。前一版完整主报告保存在 `THEORETICAL_CEILING_before_ready_retraction_20261128.md`。

## 2. LD.RED 主对照，结果不变

A：两条 LD.RED x32。B：两条普通 load x32，再显式计算相同 max。保持读取粒度一致；另有单条 x64 对照，不混入主归因。

| Shape (B,H,S,D) | LD.RED，ms | 普通 load＋max，ms | 加速比例 B/A−1 |
|---|---:|---:|---:|
|(1,16,8192,128)|0.367202|0.371970|1.298%|
|(1,16,16384,128)|1.371431|1.390663|1.402%|
|(1,16,170100,128)|136.045552|137.710563|1.224%|
|(1,16,510300,128)|1219.929163|1227.090615|0.587%|
|(1,40,170100,128)|341.082352|344.844759|1.103%|
|(1,40,510300,128)|3106.815908|3123.675218|0.543%|

每轮10次预热、10次测量，前后反序，取主 GPU kernel 的最优有效样本；主机循环和启动等待不计入。21项 golden 检查覆盖非对齐长度，各变体 O/LSE digest 相同；超长序列做输出一致性检查，没有声称超大 golden 已通过。详见 [ABLATION_RESULTS.md](ABLATION_RESULTS.md)。

## 3. 当前有效的理论约束

范围是原生 A 的 ResidualMask 模板、B=1、等头数、D=128、2-SM，未触发 mask 的稳态主循环。cluster tile为 M256/N128，每 SM 的 QK＋PV 工作量：

`F = 4 × 128 × 128 × 128 = 8,388,608 FLOP/KV`。

按每 SM 每cycle 16,384个稠密FP8 FLOP，Tensor Core 服务需求为 `F/16384=512 cycles`，QK/PV各256。独立SS/TS流、scale-copy及全卡148SM测试支持该服务速率，原有时钟/功耗适用范围不扩大。

| 约束 | cycles/KV | 当前解释 |
|---|---:|---|
| Tensor Core 服务 |512|工作量÷稠密FP8容量|
| score EX2 主体服务 |416|26/32使用EX2；不等于整个softmax|
| controller已约束的顺序/读取等待 |533|470编码间隔＋49 MMA读等待＋14 copy读等待；ready额外延迟放松为0，此项未加分支迁移|
| 四轮重新推导的依赖＋资源窗口图 |2197/3 = 732.333|39710条新约束已核验；第四轮无新约束，独立算法确认所选131锚点、三层窗口闭包固定点|
| 最忙SMSP发射工作量 |**786**|G0 284＋G1 273＋correction 23＋MMA 206；沿用已说明的模4共享分组条件|

资源窗口闭包在第四轮达到固定点，独立算法检查全部35192个窗口后通过。这只证明所选约束生成方法已收敛，不证明实际硬件可按该周期调度；详见 [READY_RELAXED_FIXED_POINT.md](READY_RELAXED_FIXED_POINT.md)。\n\n这些项取最大值，不能相加。当前最强已建立约束是发射工作量；**尚不能把它称为真实硬件的唯一或实际最大瓶颈**。696个已校准浮点寄存器使用关系的复核没有发现漏掉的约束；这不覆盖RF端口/仲裁或所有未校准指令。

## 4. 算力上限与实测比较

`T ≥ 786`，`P_upper(f) = 148 × 8,388,608 × f / 786`，同频稠密峰值比例上限为 `512/786 = 65.1399%`。

| 口径 | 条件上限 |
|---|---:|
| 标称4.5 PFLOPS dense等比例归一化 |**{m['nominal_4_5_pflops_normalized_ceiling']:.6f} PFLOPS**|
| 148SM、2032MHz同频指令峰值 |**{m['ceiling_at_2032_mhz_pflops']:.6f} PFLOPS**|

两种口径不同；9PFLOPS sparse不是本次分母。主测试频率会变化，下表不是严格同频利用率。

| H | S | 实测PFLOPS | /标称dense 4.5PF | /标称口径条件上限 |
|---:|---:|---:|---:|---:|
{rows}

单独的NCU基础频率诊断：H16/S170100实测1.049021PFLOPS，对应参考频率范围内条件上限1.705878–1.711891PFLOPS，占比 **{100*lo:.2f}%–{100*hi:.2f}%**。基础频率下的独立全卡容量探针曾LaunchFailed，未用于模型；该状态的容量迁移仍未完成验证。

当前证据仍不能支持“性能已经接近完整理论极限”。差距既不能通过拟合FA实测补成延迟，也不能全部称为可优化空间；遗漏的实际等待和调度成本可能占据其中一部分。

## 5. 未完成工作与复核入口

仍需独立分离原生单检查的结果等待、混合执行/读取排队及调度约束，再判断实际最大瓶颈。固定往返时间不能直接加入既有TC completion tail；旧往返敏感性结果依赖61的图，只供历史比较。禁止把完整FA时延反推为模型参数。

当前入口为 `ceiling_comparison.py`（调用 `ceiling_comparison_ready_relaxed.py`），先构建理论，再读取FA实测作比较；输出为 `ceiling_comparison.json`。新证明在 `pipeline_ready_relaxed_round1`至`round4.json`、`pipeline_ready_relaxed_summary.json`、`pipeline_ready_relaxed_extension_summary.json`及独立复核`pipeline_ready_relaxed_fixed_point_audit.json`。`controller_bound.py/json` 同步采用ready=0。原始实验、失败构建、全部输出和散列见校准纠错报告。

主目标继续进行，完整最大瓶颈和紧上限尚未证明。
'''
(p/'THEORETICAL_CEILING.md').write_text(text,encoding='utf-8',newline='\n')
print('CURRENT_REPORT_READY_CORRECTION_WRITTEN')
