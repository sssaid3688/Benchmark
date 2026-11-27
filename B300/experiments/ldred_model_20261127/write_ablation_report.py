#!/usr/bin/env python3
"""Render accepted ablation measurements, preserving primary/control distinction."""
import json
from pathlib import Path
root=Path(__file__).resolve().parent
data=json.loads((root/'ablation_summary.json').read_text())
fixed=json.loads((root/'fixed_clock_summary.json').read_text())
lines=['# B300 MXFP8 FA：ld.red 消融结果','',
'本轮六个 shape 的主测试全部完成。保持 x32 读取粒度不变，ld.red 的最优吞吐收益为 **0.54%–1.40%**；同频补充测试中，S=170100 的收益约 **1.27%**。这条指令有可重复的小幅收益，但不是当前 FA 性能差距的主要来源。完整理论瓶颈模型另行记录，以下实测周期不作为理论模型输入。','',
'## 对照定义与计时','',
'- A：两次 x32 TMEM load，并在 load 中各取 max，随后合并。',
'- B：两次普通 x32 TMEM load，再用原有四累加器做 64 元素 max；这是主要因果对照。',
'- C：一次普通 x64 TMEM load，再做同样的 max；额外改变了加载粒度，单独报告。',
'',
'B=1，D=128，等头数、非 causal、2-SM、MXFP8 QK/PV，保留原 MUFU 分流和精度修复。每进程预热 10 次、测量 10 次，按 A/B/C 与 C/B/A 两轮，共 20 样本/变体/shape。主数据来自 Nsight Systems 的 GPU 主 kernel 起止时间，不含 CPU 循环、主机启动和等待。TFLOPS 按有效工作量 4×B×H×S²×D 计算。','',
'启动前要求 GPU 连续空闲 10 秒；期间约每 250 ms 检查外部进程。有限采样不能排除更短的外部任务。这里只保留监控合格的样本。','',
'## 主结果：每组最优值','',
'| H | S | A ld.red ms | B 普通 x32 ms | C 普通 x64 ms | A TFLOPS | A 相对 B 吞吐提升 | A 相对 C 吞吐提升 |',
'|---:|---:|---:|---:|---:|---:|---:|---:|']
for r in data:
    lines.append(f"| {r['h']} | {r['q']} | {r['ldred_best_ms']:.6f} | {r['load32_best_ms']:.6f} | {r['load64_best_ms']:.6f} | {r['ldred_tflops']:.2f} | {r['ldred_speedup_pct']:.3f}% | {r['vs_load64_speedup_pct']:.3f}% |")
lines+=['','吞吐提升定义为 T_B/T_A−1；时延下降为 1−T_A/T_B，两者不混用。全部样本、中位数、每轮最优值在 performance.json 和 ablation_summary.json 中。','',
'## 同频补充对照','',
'长序列达到约 1100 W 功耗限制后频率会变化，不能把所有样本当作固定 2032 MHz。为检查这个干扰，另用 NCU base clock control 做一遍同频对照，实际 GPC 频率约 1080 MHz。每 kernel 仅一遍采集，cache-control=none，仍为预热 10、测量 10、两轮反序。NCU 会改变运行环境，因此下表只作收益交叉验证，不替代上面的主性能。','',
'| S | 变体 | 最优 ms | 中位数 ms | 实际 GPC MHz 范围 |','|---:|---|---:|---:|---|']
for r in fixed:
    lines.append(f"| {r['q']} | {r['arm']} | {r['best_ms']:.6f} | {r['median_ms']:.6f} | {r['mhz_range'][0]:.1f}–{r['mhz_range'][1]:.1f} |")
for q in [8192,170100]:
    a,b,c=[next(r for r in fixed if r['q']==q and r['arm']==arm) for arm in ['ldred32','load32_max','load64_max']]
    lines+=['',f"S={q}：A/B 最优时延比对应吞吐提升 {(b['best_ms']/a['best_ms']-1)*100:.3f}%；A/C 为 {(c['best_ms']/a['best_ms']-1)*100:.3f}%。以每组最小 SM elapsed cycles 作频率归一化诊断，A/B 为 {(b['best_cycles']/a['best_cycles']-1)*100:.3f}%。这些是实测诊断量，不是理论 cycles。"]
lines+=['','## 精度与编译审计','',
'计划内 21 次 O/LSE golden 检查全部通过：H=16，S=127、129、8192、8193×3、16385，三变体逐个检查。每组 O/LSE 输出摘要也相同；摘要相同是本轮输出一致性的证据，不是覆盖所有输入的形式证明。长序列性能测试未运行巨大的 golden。','',
'| S | O 最大绝对误差 | LSE 最大绝对误差 |','|---:|---:|---:|',
'|127|0.006104|0.000013|','|129|0.004028|0.000017|','|8192|0.000671|0.000012|','|8193（三轮）|0.000708|0.000014|','|16385|0.000408|0.000014|','',
'误差相对于仓库 MXFP8 golden；日志只打印到六位小数。仓库 FP8 判定阈值为最大绝对误差 <0.1 且平均绝对误差 <0.1，O/LSE 分别检查；上表同时给出实际误差，避免只报宽松阈值下的 pass。三变体的误差统计一致。masked 尾块必须在 mask 后重新取 max，三者均保留这一逻辑。','',
'已分别审计实际运行的 NoMask 和 ResidualMask 固定长度模板。NoMask 的 A→B 差异是 −2 LDTM.STAT.x32、+2 LDTM.x32、+32 FMNMX3；ResidualMask 是 −4 STAT、+4 普通 x32、+32 FMNMX3。两模板中 A/B 的其他 opcode 计数各自完全一致。静态计数不能直接充当每 tile 的动态计数。编译器仍可能重排指令、重新分配寄存器，这是这种实现级消融的一部分。','',
'运行时三变体均为 512 线程/CTA、报告寄存器数 128、动态共享内存 179632 B、2-CTA cluster。softmax 使用动态寄存器配额 184；不能把静态 resource 报告的 128 当作每个 softmax warp 的实际配额。','',
'监控曾把本进程退出瞬间的 NVML “[No data]” 误判为外部进程。已用 PID、启动时间与进程组核对归属，保留原始日志；一个缺失计划项采用首个完整、可证明无外部进程的既有 trace 恢复，不从额外重试中挑最快者。审计记录见 teardown_recovery_audit.json。','',
'## 复现与文件','',
'- 远端工作树：/workspace/oyhj/Bench/Benchmark_b300_ldred_model；分支 b300-fa-ldred-model-20261127。',
'- 精度基线 dd578affc；实验初始提交 64f590ca68625771a342cdd01b071911f6e193f4；后续结果提交 0f35630d0。理论模型仍在进行，以保存的源码和二进制 SHA256 为准。',
'- CUTLASS 2e602843e75100d0e03934efb386b3e1e35d7907；CUDA 13.0.88；sm_103a；148 SM B300 SXM6 AC。',
'- ablation_summary.json/csv：完整主结果；performance.json：36 组有效运行及全部 360 个计时样本。',
'- fixed_clock_summary.json：同频对照；remote_snapshot：本轮日志、CSV、监控和审计备份。',
'- run_ablation.py、audit_binaries.py、source、experiment.patch：复现入口与改动；二进制 SHA256 在 binary_hashes.json / binary_audit*.json 中。',
'',
'本报告只把已完成的消融结果作为结论，不据此宣称已经找到完整 FA 的最大瓶颈。']
(root/'ABLATION_RESULTS.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
print(root/'ABLATION_RESULTS.md')
