"""Report the scoped independent calibration without claiming full bottleneck."""
from pathlib import Path
import json
p=Path(__file__).resolve().parent
d=json.loads((p/'ceiling_comparison.json').read_text());m=d['model']
u=json.loads((p/'pipeline_uniform_ready_extension.json').read_text())
probe=json.loads((p/'ready_result_summary.json').read_text())
controller=json.loads((p/'controller_bound.json').read_text())
assert probe['conditional_result_model_supported'] and u['uniform_ready_cycles']==36
assert m['ready_check_cycles_used']==dict(uniform=36,vector_or_mixed=0)
period=m['conditional_combined_bound_cycles'];graph=u['certificate']
rows='\n'.join(f"|{r['h']}|{r['s']}|{r['observed_pflops']:.6f}|{100*r['fraction_of_nominal_dense_peak']:.2f}%|{100*r['ratio_to_nominal_normalized_bound']:.2f}%|" for r in d['main_performance_comparison'])
lo,hi=d['base_clock_diagnostic']['ratio_range']
detail=f'''# B300单条ready检查：36-cycle条件校准及计时边界

结论：独立微基准支持**已完成barrier、uniform地址、单个活跃warp**下，从PHASECHK发射到结果等待释放约36 cycles。没有使用完整FA的运行时间或cycles拟合这个值。它仅条件迁移到地址形式匹配的5个原生检查节点；另外6个vector/mixed地址节点仍未校准。

## 1. 最初的时钟对照为何不能识别延迟

初版共1492次启动，所有predicate输出及原始时间戳通过逐字节验证。主配对只改变结束时钟的一个wait位；开始间隔1/3/7对应窗口2/4/8 cycles，加wait位没有变化。旧分析器的`single_instruction_identification_supported=true`只是数值窗口检查通过，不能证明单条指令只需1 cycle；本报告及`ready_single_identifiability_review.json`覆盖这一物理解释。

该版本把检查到结束时钟的间隔设成1。后续单变量对照说明，这个过紧间隔没有可靠地捕获结果等待，不能用于校准。未把1 cycle加入FA。

## 2. 失败控制及最小间隔对照

为验证等待边界，另一个原型在SEL之后放置BRA.U再读结束时钟。首次未完成barrier检查就失败：窗口0、线程0读到1，期望0；只尝试1次启动，零有效性能样本，立即停止。计划中的2012次测试没有运行。失败时host先检查再写文件，因此未保存完整失败buffer；首个错误及空输出文件原样保留。

只将phase操作数从可能被复用的R2改为整个循环保持0的R12，单字节修改，首次未完成状态仍失败。这说明单改phase来源不足以修复该原型。随后仅将PHASECHK编码间隔1改为2或3，两个变体的未完成/已完成状态均通过，共4次启动。已完成状态的完整路径都是40 cycles；未完成状态是7762 cycles，后者包含TRY等待行为，不能当ready延迟。

这组对照证明间隔在该原型中影响正确性；它不证明所有B300指令或所有scoreboard都遵循同一个两周期规则，也没有发现生产FA代码错误。

## 3. 修正后的独立校准

使用另一份相同设备指令的host驱动，仅把原始两时钟实验的producer间隔设为2/3。保持512线程、CUDA报告shared总量179632 B、22寄存器、零spill；每对二进制仍只差结束时钟的一个wait位。无PTX回退，修改后的SASS逐条核对。

训练条件：开始间隔1、producer间隔2、32个内部窗口、单warp；每配置10次预热和10次正式启动。两臂中位数分别为3和37 cycles，因此冻结：

`L = 37 - 3 + 2 = 36 cycles`。

在正式留出启动之前保存了这个数值和文件散列。留出覆盖producer间隔2/3、开始间隔1/3/7、32/128窗口、前后反序，共48个条件。预先固定的预测是：

`early = start_gap + producer_gap`

`wait = start_gap + max(36, producer_gap)`。

全部48项的最小值、中位数和最大值都等于预测值；没有删去首个内部窗口或异常值。正式留出共38400个窗口。包括smoke、训练和预热，共1024次启动，全部参与线程的predicate与非参与区哨兵、全部原始时间戳及摘要均验证。先前独立的40-cycle控制也与`1+36+2+1`一致，但没有拿它拟合36。

## 4. 迁移范围与理论模型

原生图有11个检查节点；5个uniform地址节点为`{', '.join(u['uniform_nodes'])}`，另6个使用vector/mixed地址。所有节点首次观察write tag的编码距离至少2；controller四处producer间隔分别2/3/2/2，符合修正探针的范围。

仅对5个uniform节点加入36-cycle结果边。ready=0时已证明的资源约束通过单调加强保持有效；没有复用任何61-derived边。得到精确依赖图环比`{graph['exact']}`（{graph['cycles']:.6f} cycles），当前综合下界仍为{period:g} cycles/KV。该加强图尚未重新完成资源窗口闭包，不继承旧零延迟图的“固定点”标签。

native混合负载和不同工作频率的迁移仍有条件；尤其基础频率状态未对这项独立校准做验证。旧61校准仍撤回；旧展开流38候选仍未通过其留出。这里的36也不应与独立local-role handoff参数38混淆。

## 5. 原始记录

|归档|内容|SHA256|
|---|---|---|
|ready_single_probe_raw.tar.gz|初版1492次全部数据、二进制及未运行编译原型|3fdb35e30b0e4a9b5a60b4130b68957596e8742b849bf79edeb6add9304f9e3c|
|ready_gate_failure_raw.tar.gz|分支原型首次失败及全部未运行变体|06829a5e0bfa8ceb03a013c44678e56218441d473161a3a3907233791cf2d489|
|ready_result_raw.tar.gz|修正1024次、phase失败与4次间隔对照|d9bf0dd82bcad1240efc1a886060512df74aeca309af3c434909d0d0f44b2e24|

本次共2522次启动尝试：2520次通过输出检查，2次失败原型，失败样本不参与延迟校准。全部raw归档先核验，之后才整理展示版SASS或当前报告。未运行NCU/SourceCounters/globaltimer，也未改变生产FA、LD.RED消融结果或完整FA性能文件。

下一步需要检验vector/mixed地址检查，并继续独立识别混合调度/读取/同步反馈约束。最大瓶颈和紧上限仍未证明。
'''
(p/'READY_RESULT_CALIBRATION.md').write_text(detail,encoding='utf-8',newline='\n')
main=f'''# B300 MXFP8 FA：理论模型与LD.RED消融

更新：2026-11-28，加入uniform地址ready检查的独立36-cycle校准。**LD.RED消融完成；实际最大瓶颈仍未确认。** 当前条件下界为**{period:g} cycles/稳态KV tile**，对应同频dense FP8峰值的**{100*m['same_clock_dense_peak_fraction_at_most']:.4f}%**。这是由工作量、资源容量和依赖约束计算的界限，不是完整FA实测cycles。

## LD.RED主对照

A使用两条LD.RED x32；B使用两条普通load x32再计算相同max。每轮10次预热、10次测量，前后反序，取主GPU kernel的最优有效样本，主机循环及启动等待不计入。21项golden覆盖非对齐长度，各变体O/LSE摘要相同；超长序列只声称输出一致性，未声称超大golden通过。

|Shape (B,H,S,D)|LD.RED ms|普通load＋max ms|加速 B/A−1|
|---|---:|---:|---:|
|(1,16,8192,128)|0.367202|0.371970|1.298%|
|(1,16,16384,128)|1.371431|1.390663|1.402%|
|(1,16,170100,128)|136.045552|137.710563|1.224%|
|(1,16,510300,128)|1219.929163|1227.090615|0.587%|
|(1,40,170100,128)|341.082352|344.844759|1.103%|
|(1,40,510300,128)|3106.815908|3123.675218|0.543%|

详见[ABLATION_RESULTS.md](ABLATION_RESULTS.md)。这些性能原始文件未改动。

## 理论cycles

范围为原生A的ResidualMask模板、B=1、等头数、D128、2-SM、未触发mask的稳态循环。cluster tile为M256/N128，每SM每KV的QK＋PV工作量为`4×128³=8,388,608 FLOP`。按每SM每cycle16384个dense FP8 FLOP，TC服务需求为512 cycles，QK/PV各256。独立全卡148SM服务实验支持这一速率，但原有时钟/功耗范围不扩大。

|约束|cycles/KV|解释|
|---|---:|---|
|Tensor Core服务|512|工作量÷容量|
|score EX2主体服务|416|26/32使用EX2；不是整个softmax串行链|
|controller顺序及已校准等待|{controller['controller_cycles']}|编码间隔及MMA/copy读取、uniform ready36；此子计算未加入前向分支迁移|
|ready=0资源闭包图|2197/3 = 732.333|131锚点、三层窗口固定点，独立验证35192窗口|
|加入5处uniform ready36的依赖图|{graph['exact']} = {graph['cycles']:.3f}|零延迟旧约束由单调加强保留；加强图尚未重做闭包|
|最忙SMSP发射工作量|786|284＋273＋23＋206；采用已说明的模4共享分组条件|

上述约束取最大，不能相加。当前最强已建立约束是发射工作量，但尚未证明它是真实运行中的最大或唯一瓶颈。

36 cycles来自独立实验：`37−3+2`，1024次启动全部输出通过，48个预先冻结的留出条件全部符合预测。仅5个uniform地址节点采用36；其余6个vector/mixed节点未知，仍放松为0。零不是测得的零延迟。完整实验与失败对照见[READY_RESULT_CALIBRATION.md](READY_RESULT_CALIBRATION.md)。

此前61-cycle复合校准及依赖它的803.333-cycle结论仍撤回；旧38展开流候选未被采用。初版紧邻时钟得到的1-cycle候选也未采用。

## 算力上限与实测比较

`T≥{period:g}`，`P_upper(f)=148×8,388,608×f/T`。同频dense比例上限为`512/T={100*m['same_clock_dense_peak_fraction_at_most']:.4f}%`。

|口径|条件上限|
|---|---:|
|标称4.5 PFLOPS dense等比例归一化|{m['nominal_4_5_pflops_normalized_ceiling']:.6f} PFLOPS|
|148SM、2032MHz同频指令峰值|{m['ceiling_at_2032_mhz_pflops']:.6f} PFLOPS|

两种口径不同；9PFLOPS sparse不是分母。主测试频率会变化，下表不是严格同频利用率。

|H|S|实测PFLOPS|/标称dense 4.5PF|/标称口径条件上限|
|---:|---:|---:|---:|---:|
{rows}

单独NCU基础频率诊断的占比为{100*lo:.2f}%–{100*hi:.2f}%。基础频率的独立全卡容量与新uniform36校准迁移均未完成验证，不能把这一比例当作已验证的完整硬件利用率。

当前证据不能支持“已经接近完整理论极限”。剩余差距不能用FA实测反推成延迟，也不能全部称为可优化空间；未建模的调度、读取、同步等待可能占据其中一部分。

## 当前入口与未完成项

`ceiling_comparison.py`调用`ceiling_comparison_uniform_ready.py`，在构建理论并核验证明文件之后才读取FA性能用于比较。当前证明为`pipeline_uniform_ready_extension.json`。旧零延迟闭包证据保持不变，当前加强图不声明闭包固定点。

仍需独立校准vector/mixed地址检查并识别混合执行/排队约束。完整最大瓶颈和紧理论上限尚未证明，任务继续进行。
'''
(p/'THEORETICAL_CEILING.md').write_text(main,encoding='utf-8',newline='\n')
next_text='''# 下一步：vector/mixed地址检查与加强图

uniform地址的36-cycle条件校准已完成，见READY_RESULT_CALIBRATION.md；不要重复1024次已完成实验。初版1492次时钟控制、两个失败原型、4次间隔smoke均已归档。当前没有待运行GPU任务。

1. 模型有11个检查节点，其中6个是vector/mixed地址。可从未运行过的ready_single_check_source编译原型检查其`[R21+UR6+0x2bc20]`形式，设计匹配地址来源和phase生存期的独立对照。不能直接把uniform36赋给这些节点。
2. 必须保留producer到首个wait观察至少2的探针范围。间隔1的紧邻clock对照未捕获结果等待；移动SEL到1时假状态失败。稳定phase来源单独修改仍失败，间隔2/3修复该测试支架，但不建立普适scoreboard规则。
3. 新实验在GPU正式启动前冻结训练/留出、容差、二进制修改范围；校准训练后再冻结数值并启动留出。保留所有输出；失败时应先保存完整buffer再报错，改host后必须验证设备指令完全不变。
4. 原生分支、寄存器来源、混合负载和时钟状态的迁移仍要分别检验。禁止使用完整FA运行时间或cycles拟合常数。
5. 旧ready0资源闭包已达固定点；当前uniform36加强图尚未重做闭包。不要把旧图的固定点标志自动传播到新图，也不要复用已撤回的61-derived约束。

不重跑被隔离的globaltimer+NCU SourceCounters；不把任何新微基准的通过当成完整FA最大瓶颈已证明。
'''
(p/'READY_SINGLE_CHECK_NEXT.md').write_text(next_text,encoding='utf-8',newline='\n')
print('UNIFORM_READY_REPORTS_WRITTEN',period,graph['exact'],controller['controller_cycles'])
