"""Render the verified resource-window evidence and update the model overview."""
from pathlib import Path
import json
p=Path(__file__).resolve().parent
c=json.loads((p/'pipeline_resource_window_certificate.json').read_text())
m=json.loads((p/'ceiling_comparison.json').read_text());model=m['model'];bound=model['conditional_combined_bound_cycles']
rows=[]
for r in c['closure_rounds']:
    cycle=r['lower_cycle'];weight=sum(e['cycles'] for e in cycle);lag=sum(e['lag'] for e in cycle)
    rows.append(f"| 冻结上一轮后继续推导，轮 {len(rows)+1} | {r['all_cuts_verified']:,} | {weight}/{lag} = {r['recurrence_cycles']:g} |")
details=[]
for i,r in enumerate(c['closure_rounds'],1):
    details.append(f"### 闭合轮 {i} 的关键资源窗口\n")
    for x in r['critical_new_cuts']:
        e=x['edge'];details.append(f"`{e['src']}` → `{e['dst']}`，跨 {e['lag']} 次迭代，资源 `{x['resource']}`：\n\n"
                                  f"`{x['release_threshold']}（释放前置）＋{x['work']}（{x['jobs']} 个操作的资源工作量）＋{x['completion_margin_threshold']}（完成后置）＝{e['cycles']} cycles`。\n")
    cycle=r['lower_cycle'];weight=sum(e['cycles'] for e in cycle);lag=sum(e['lag'] for e in cycle)
    details.append(f"把以上窗口边与证书中的其他依赖边首尾连接，总计 {weight} cycles、{lag} 次迭代，因此平均至少 **{weight}/{lag} = {r['recurrence_cycles']:g} cycles/KV**。完整边列表保存在摘要证书中。\n")
ratios=[r['ratio_to_nominal_normalized_bound']*100 for r in m['main_performance_comparison']]
text=f'''# B300 MXFP8 FA：资源容量与串行依赖的联合周期下界

2026-11-28。当前可证明的条件下界由 786 提高到 **{bound:g} cycles/稳态 KV tile**。这是从原生指令图、独立探针参数和资源互斥推导的结果，**没有使用完整 FA 实测耗时拟合**。它仍是乐观下界，尚未证明实际最大瓶颈或上限紧度。

## 1. 为什么不能只比较资源工作量和一条串行链

原生模型包含 794 个节点、889 条依赖边。最忙 SMSP 的发射工作量是 786 条指令，Tensor Core 工作量是 512 cycles，已有逐指令循环依赖约束是 772 cycles。这些量不能直接相加；不同资源可能重叠。但依赖也会把资源工作限制在一个更窄的时间窗口内，额外形成有效约束。

对同一个容量为 1 的资源，选择一组操作 j，资源占用宽度为 w(j)。若已有依赖保证：

`t(j) ≥ t(A) + r`，且 `t(j) + w(j) ≤ t(B) − s`，

这些操作的资源区间均位于 `[t(A)+r, t(B)−s]`。因为同一资源不能重叠：

**`t(B) − t(A) ≥ r + Σw(j) + s`。**

释放和完成余量来自图中的最长依赖路径。完成余量 s 可以为负，代码保留符号；不同资源只取最强约束，不把其工作量相加。同一指令若在不同迭代出现，使用明确的迭代编号区分。

## 2. 理论推导及验证结果

| 推导步骤 | 新增且逐项核验的资源约束 | 图的循环下界 cycles/KV |
|---|---:|---:|
| 基本因果窗口 | 1,046 | 772 |
| 14 个反馈端点，加释放/完成余量 | 285 | 772 |
| 扩展到 131 个结构性分叉/汇合端点 | 29,416 | 1549/2 = 774.5 |
{chr(10).join(rows)}

共验证 **{c['total_cuts_verified']:,}** 条新约束。端点选择按图结构，窗口展开三次迭代；没有假设实际执行必须每 tile 重复相同调度。

另检查了谓词影响：全部有效资源边只使用 issue 或 packed/max 共享资源，后者对应的 233 个节点均为无谓词指令。因此新约束没有把可能不执行的谓词浮点运算计成必需执行工作。谓词指令仍占用 issue，以及原始依赖和固定资源占用宽度，继续属于已有条件假设；复核见 `resource_window_predication_audit.json`。

每轮都先冻结上一轮完整图，然后从该图推导新边。同一轮内不互相引用新结论，因此证明是从原始依赖出发的有限归纳，避免循环论证。后续检查器重新计算最长路径、操作集合、资源工作量、全部循环证书以及精确有理数势函数。

初始 774.5 的两条关键边分别为 `g0:a3a0 → g0:9c40`（跨两迭代，454+576+264=1294）与 `g0:9c40 → g0:a3a0`（同迭代，98+118+39=255）。其闭环为 `(1294+255)/2=774.5`。

{chr(10).join(details)}
“精确”只表示**所选放松图的最大循环均值**：一条循环证明不可能更低，满足全部差分约束的有理数势函数证明该图不会给出更高值。势函数不是硬件上可执行的完整调度，不能据此宣布 FA 能达到这个周期。

## 3. 换算 FP8 理论算力上限

适用范围为 native LD.RED、ResidualMask、非 masked 稳态循环、等头数、D=128、2-SM。一个 cluster 计算 M=256、N=128，折算每 SM 每 KV 为：

`F = 4×128×128×128 = 8,388,608 FLOP`。

稠密 FP8 Tensor Core 每 SM 每 cycle 16,384 FLOP，因此理想 TC 服务为 `8,388,608/16,384 = 512 cycles`。联合下界取最大值后为 {bound:g}：

- 同频稠密 FP8 峰值比例上限：`512/{bound:g} = {model['same_clock_dense_peak_fraction_at_most']*100:.4f}%`。
- 以标称稠密 FP8 4.5 PFLOPS 归一化：`4.5×512/{bound:g} = {model['nominal_4_5_pflops_normalized_ceiling']:.6f} PFLOPS`。
- 按 148 SM、2032 MHz：`148×8,388,608×2032e6/{bound:g} = {model['ceiling_at_2032_mhz_pflops']:.6f} PFLOPS`。

两个绝对算力值使用不同频率口径，不能混称同一理论峰值。长序列的原有实测约 1.717–1.749 PFLOPS，占标称归一化条件上限约 {min(ratios):.2f}%–{max(ratios):.2f}%；这些比较在理论证书构造完成之后才读取。主 benchmark 的时钟变化，不能把该比例称作严格同频利用率。原始实测数据没有重跑或修改。

8192/16384 的 NoMask 模板尚未做同一逐指令推导，不直接套用这个界。

## 4. 能说明什么，尚不能说明什么

已建立的约束表明，当前代码的限制包含 **发射容量与软最大值/控制流水依赖的组合**，比单独 786 条发射工作更严格。Tensor Core 的 512 cycles 并不是该代码唯一的限制。

但本模型仍未识别完整寄存器读取、复用、转发、排队和跨 SM 通知机制。三组新 GPU 对照表明操作数位置和 yield 会显著改变混合行为，且简单缓存假设有失败对照，见 `FP8_DISPATCH_RESULTS.md`。这些探针周期没有被硬加进 FA 模型，也没有选用更接近实测的候选调度器。

因此当前不能支持“性能已接近紧的理论极限”。两轮窗口闭合也没有证明所有有效约束已经收敛。后续只有得到新的可证明约束或独立校准参数，才应继续收紧；不能把未知延迟调到实测值。

## 5. 复现与原始证据

- `pipeline_resource_window_certificate.json`：紧凑证书、关键边、全部原始证明 hash、假设及限制。
- `pipeline_resource_windows_audit.json`、`pipeline_energetic_closure_audit.json`：逐项检查记录；后者还保存关键窗口的完整操作集合。
- `pipeline_resource_windows_raw.tar.gz`：未经格式归一化的全部证明 JSON、脚本、原生 SASS 和依赖输入。大体积约束表保存在该归档内。
- 按 `pipeline_resource_window_cuts.py`、`pipeline_energetic_windows.py`（普通与 `--structural`）、`refine_energetic_structural.py`、`audit_pipeline_resource_windows.py`、`pipeline_energetic_closure.py`、`audit_energetic_closure.py`、`summarize_pipeline_resource_windows.py` 的顺序，在独立目录解包后复现。脚本拒绝覆盖已有结果；无需 GPU。环境记录见 `dispatch_yield_cpu_environment.json`。

审核 hash 指向原始字节；Git 中可读文本的换行归一化另有映射。LD.RED 的优先消融已完成，收益 0.54%–1.40%，见 `ABLATION_RESULTS.md`。
'''
f=p/'PIPELINE_RESOURCE_WINDOWS.md';assert not f.exists();f.write_text(text,encoding='utf-8',newline='\n')
overview=p/'THEORETICAL_CEILING.md';old=overview.read_text(encoding='utf-8')
heading='# B300 MXFP8 FA：理论 cycles、条件上限与实测对比\n'
assert old.startswith(heading)
notice=f'''\n**最新有效结论：条件下界已由 786 提高到 {bound:g} cycles/KV。** 新的资源窗口归纳证明独立核验了 {c['total_cuts_verified']:,} 条约束，未读取 FA 实测时间。对应同频稠密 FP8 比例上限 {model['same_clock_dense_peak_fraction_at_most']*100:.4f}%，标称 4.5 PFLOPS 归一化为 {model['nominal_4_5_pflops_normalized_ceiling']:.6f} PFLOPS。完整推导见 `PIPELINE_RESOURCE_WINDOWS.md`；当前比较数据以 `ceiling_comparison.json` 为准。实际最大瓶颈及上限紧度仍未证明。\n\n450 个源位置/yield 独立配置现已完成，见 `FP8_DISPATCH_RESULTS.md`。下文保留此前模型的推导和数值作为历史证据，其中“等待 GPU”“整体仍为 786”及第 4–5 节旧上限比较已被上述新证书替代。\n\n---\n\n'''
overview.write_text(heading+notice+old[len(heading):],encoding='utf-8',newline='\n')
print('WROTE_RESOURCE_WINDOW_REPORT',bound)
