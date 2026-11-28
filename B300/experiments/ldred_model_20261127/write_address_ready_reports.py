"""Write current results and limits without confusing calibration with FA time."""
from pathlib import Path
import json
p=Path(__file__).resolve().parent
d=json.loads((p/'ceiling_comparison.json').read_text());m=d['model']
v=json.loads((p/'ready_address38_validation.json').read_text())
c=json.loads((p/'pipeline_address_ready_closure_summary.json').read_text())
a=json.loads((p/'pipeline_address_ready_fixed_point_audit.json').read_text())
assert v['conditional_address38_supported'] and a['selected_operator_fixed_point']
assert m['ready_check_cycles_used']==dict(uniform=36,vector_or_mixed=38)
period=m['conditional_combined_bound_cycles']
ab=json.loads((p/'ablation_summary.json').read_text())
abrows='\n'.join(f"|(1,{r['h']},{r['q']},128)|{r['load32_best_ms']:.6f}|{r['ldred_best_ms']:.6f}|{r['ldred_speedup_pct']:.3f}%|" for r in ab)
rows='\n'.join(f"|{r['h']}|{r['s']}|{r['observed_pflops']:.6f}|{100*r['ratio_to_nominal_normalized_bound']:.2f}%|" for r in d['main_performance_comparison'])
vector=json.loads((p/'ready_vector_v2_summary.json').read_text())
max_tail=max(x['maximum']-x['prediction'] for x in v['vector_secondary_checks'])
roundrows='\n'.join(f"|{i+1}|{r['new_cuts']}|{r['recurrence_exact']}|" for i,r in enumerate(c['records']))
main=f'''# B300 MXFP8 FA：LD.RED消融与当前理论模型

更新：2026-11-28。**LD.RED使整个FA主kernel的最优样本性能提高0.54%–1.40%。实际最大瓶颈仍未确认。**

## LD.RED整体收益

A使用两条LD.RED x32；B使用两条普通load x32再计算相同max。每轮10次预热、10次正式测量，前后反序，各版本共20个测量样本，取最优有效值。时延来自GPU主kernel，不含CPU循环、启动和等待时间。

|Shape (B,H,S,D)|普通load＋max ms|LD.RED ms|加速 B/A−1|
|---|---:|---:|---:|
{abrows}

这是最优样本比较，不是置信区间；主测试频率有变化。21项golden检查含非对齐序列，O/LSE摘要在各变体间相同；超长序列只验证输出一致性，未声称完整超大golden通过。单条x64加载是另一个粒度对照，不混入主归因。详见[ABLATION_RESULTS.md](ABLATION_RESULTS.md)。性能原始文件未改动。

## 理论cycles与算力上限

范围：原生A的ResidualMask模板、B=1、等头数、D128、2SM、未触发mask的稳态循环。对齐长度的NoMask特化尚未纳入该理论模型。每cluster为M256/N128，每SM每KV的QK＋PV工作量为`4×128³=8,388,608 FLOP`。每SM每cycle16384个dense FP8 FLOP，对应TC服务512 cycles。独立全卡148SM实验支持该服务率，但尚未验证所有频率/功耗条件。

|约束|cycles/KV|范围|
|---|---:|---|
|Tensor Core服务|512|QK/PV各256|
|score EX2主体服务|416|不是完整softmax串行链|
|controller顺序与已校准等待|667|uniform ready36；此子计算未加入前向分支迁移|
|当前依赖及资源窗口图|{c['selected_graph_exact']} = {c['selected_graph_cycles']:.6f}|uniform36，vector/mixed38；选定窗口闭包已独立验证|
|最忙SMSP发射工作量|786|284＋273＋23＋206；模4共享分组为条件|

各约束取最大，不能相加。当前`T≥{period:g} cycles/KV`，它是条件理论下界，不是完整FA实测cycles。当前最强已建立约束不等于已经证明的实际最大瓶颈。

`P_upper(f)=148×8,388,608×f/T`；同频dense比例上限为`512/T={100*m['same_clock_dense_peak_fraction_at_most']:.4f}%`。

|口径|条件算力上限|
|---|---:|
|标称4.5 PFLOPS dense等比例归一化|{m['nominal_4_5_pflops_normalized_ceiling']:.6f} PFLOPS|
|148SM、2032MHz同频指令峰值|{m['ceiling_at_2032_mhz_pflops']:.6f} PFLOPS|

两种口径不同；9PFLOPS sparse不是分母。主测试频率有变化，以下不是严格同频利用率。

|H|S|实测PFLOPS|/标称口径条件上限|
|---:|---:|---:|---:|
{rows}

独立NCU基础频率诊断的占比为{100*d['base_clock_diagnostic']['ratio_range'][0]:.2f}%–{100*d['base_clock_diagnostic']['ratio_range'][1]:.2f}%；基础频率下的全卡容量与ready参数迁移仍未独立验证。

## 本次同步延迟修正

5个uniform地址节点采用独立36-cycle校准；6个vector/mixed地址节点本次条件采用38 cycles。把36直接套给后两类的预先冻结预测失败，误差为2 cycles，失败结果原样保留。新38候选在向量地址测试启动前冻结，并通过另一组新的混合地址条件验证，共96个前瞻正式条件；本次3360次启动的完整输出、哨兵和时间戳全部验证。

向量地址存在少量更长窗口，最大比预测多{max_tail:g} cycles；没有删除它们。38是该已完成barrier、单warp、稳定操作数条件下的结果等待校准，不是所有负载下的最大等待。native混合执行、晚到producer、调度与RF/队列争用仍可能增加时间。

新图只保留已证明的ready0资源约束，并单调加入5处36和6处38；不复用撤回的61-derived约束。新图重新计算资源窗口闭包，共{len(c['records'])}轮，独立验证{a['windows_verified']}个窗口达到选定算子的固定点。这个固定点不是完整硬件调度证明。

此前61-cycle复合校准及依赖它的803.333-cycle结论仍撤回。旧38展开流候选仍失败；本次单条检查的38与它、以及local-role handoff38是不同证据，不能互相代用。

## 当前证据边界

模型入口`ceiling_comparison.py`调用`ceiling_comparison_address_ready.py`，完成理论构建与证明核验后才读取完整FA性能作比较。详细记录见[READY_ADDRESS_CALIBRATION.md](READY_ADDRESS_CALIBRATION.md)。

当前证据不能支持“已经接近完整理论极限”。剩余差距不能用FA实测反推成延迟，也不能全部称为可优化空间。实际最大瓶颈和紧理论上限仍需独立验证。按用户最新要求，后续扩大到整个kernel的资源、并行度、全局任务分布和生产者供给，见[WHOLE_KERNEL_TRIAGE.md](WHOLE_KERNEL_TRIAGE.md)。
'''
(p/'THEORETICAL_CEILING.md').write_text(main,encoding='utf-8',newline='\n')
detail=f'''# Mixed/vector ready检查：失败预测与独立38-cycle验证

## 结论与控制范围

uniform ready36不能直接迁移给vector/mixed地址；两类原先36预测都失败，计时等待部分最小值和中位数都多2 cycles。条件结果校准为38，已通过新条件的前瞻验证。所有实验均独立于FA整体时间，无NCU、SourceCounters或globaltimer。

每个配对二进制只有结束clock的一个write-tag wait位不同。producer间隔和开始间隔分别控制；无PTX回退，逐条SASS与资源元数据检查。512线程、单活跃warp、CUDA报告shared总量179632 B，零spill。Mixed22寄存器，vector24寄存器；两种支架外部指令不同，因此两种地址形式之间不声称是单比特因果对照。

## 完整经过

1. `ready_mixed_source`为原来未运行编译原型的host改动，64条设备指令完全一致。host在检查前保存完整buffer，包含失败时可追溯的数据。两种barrier状态、两种parity、地址偏移0/64的64次smoke全部通过；正式条件涵盖间隔2/3、开始间隔1/7、32/128窗口、前后顺序。1344次启动全部输出正确。36预测失败，控制窗口3/4/9/10，等待窗口39/45；由此产生探索性的38候选。
2. 初次`ready_vector_source`中的恒等shuffle被编译优化，PHASECHK仍是uniform地址。仅编译，没有GPU启动；完整产物归档。第二版利用`lane L`读取`L xor L=0`的shuffle保留正确地址，机器指令为`[R15+URZ+0x2bc20]`，setup在计时外。24寄存器、零spill。原始36预测保持不改，同时在该版本首次GPU启动前新增冻结的38前瞻预测。
3. Vector-v2共1344次启动，完整输出通过。原始36预测失败；前瞻38的64个正式条件最小值/中位数通过。最大窗口尾部比38模型多{max_tail:g} cycles，全部保留，没有重新放宽事先1-cycle的最小值/中位数容差。
4. Mixed新留出使用地址偏移16/32、64内部窗口、开始间隔3、producer间隔2/7、两种ready parity、前后顺序。设备指令与原mixed原型完全一致，只改host运行参数及配对控制字段。672次启动全部输出通过，32个正式条件通过冻结38预测。没有拿已经看到的旧混合地址条件重新冒充留出。

合计3360次有效启动，96个前瞻正式条件。失败的是参数迁移预测，不是FA输出精度；生产FA没有修改。所有原始输出与时间戳逐字节校验，SM时钟取同一SM的差，不比较跨SM时钟原点。每配置预热10次、正式10次。

## 模型迁移及闭包

5处uniform保留36，6处vector/mixed条件采用38。原生首次wait观察距离全部至少2；探针producer间隔为2/3/7，其中一处原生producer间隔1但更晚观察，其迁移另有条件。稳定地址/phase和已完成barrier的测量不能识别晚到producer或混合资源争用。

新图以ready0原始图及其已证资源约束为基础，加原uniform边及新vector边。以前61-derived约束均未使用。加强前当前图精确环比{c['initial_certificate']['exact']}，重新资源闭包：

|新轮次|新约束|精确环比|
|---:|---:|---|
{roundrows}

独立二维后缀和检查全部{a['windows_verified']}窗口，最大额外加强为0；环及所有边的整数势函数证书均通过。综合约束`T≥{period:g}`，完整最大瓶颈仍未证明。

## 可追溯文件

`ready_mixed_summary.json`和`ready_vector_v2_summary.json`保留原36预测失败；`ready_vector_candidate38_frozen.json`记录vector运行前冻结的候选；`ready_mixed_heldout_plan.json`记录新留出。`ready_address38_validation.json`综合报告前瞻38结果。

完整源代码、二进制、原始SASS、日志、GPU监控、每次完整buffer都保存在`ready_address_raw.tar.gz`（服务器）及同内容的`ready_address_raw.tar.xz`（本地），本地逐项验证后才规范化展示文件。此前模型和本次CPU证明在`address_ready_model_raw.zip`保留。当前入口与证明为`ceiling_comparison_address_ready.py`和`pipeline_address_ready_closure_summary.json`。
'''
(p/'READY_ADDRESS_CALIBRATION.md').write_text(detail,encoding='utf-8',newline='\n')
(p/'READY_SINGLE_CHECK_NEXT.md').write_text('''# 下一步：整个kernel的瓶颈排查

Uniform36及vector/mixed38的条件校准和本轮资源闭包已完成，详见READY_ADDRESS_CALIBRATION.md。不要重复已完成3360次启动、旧1024次uniform或已失败36迁移预测。本轮ready实验已全部结束；整核NCU首次准备kernel失败，0有效新报告，进程已退出；见whole_kernel_diagnostic_failure.json。后续优先准备Load分支寄存器预算对照。

用户最新明确要求不要局限于某个循环，要从其他角度突破。下一步优先看完整kernel的active/eligible warps、资源驻留限制、SM任务分布、HBM/L2/TMA路径、生产者供给和寄存器分配。已有WHOLE_KERNEL_TRIAGE.md列出全局证据与loader局部访存候选。不要继续重复单条ready实验；不能用完整FA时间拟合参数。新probe必须先审核SASS、保留单变量配对、固定预测与留出、保存所有原始输出后再检查。保持已建立参数的时钟/负载/地址范围。

旧61复合参数、旧38展开流模型与初版1-cycle时钟解释仍不采用。本次38是新的单条检查证据，与local-role handoff38分开。禁止重跑隔离的globaltimer+NCU SourceCounters实验。
''',encoding='utf-8',newline='\n')
print('ADDRESS_READY_REPORTS_WRITTEN',period,c['selected_graph_exact'],max_tail)
