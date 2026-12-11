"""Render the fully audited identity/no-score-exp comparison."""
import json
from prepare import H,P,sha
s=json.loads((H/'summary.json').read_text());assert s['status']=='PASS_FULL_SCORE_EXP_MATCHED_RESULTS'
rows=s['comparisons'];g=json.loads((H/'gate.json').read_text());df=json.loads((H/'dataflow.json').read_text());obs=json.loads((H/'observation_review.json').read_text())
text=['# LP-FA4 MXFP8：完整 score exp 删除对照','',
'本轮将 score exp 改为输入直通。编译后的完整函数恰好减少 256 条 MUFU.EX2，其他 opcode 的数量完全不变；没有额外替代 MOV 留下。与前一轮 exp→max 不同，该对照不再用 256 条 FMNMX 替代 exp，因而可以检查替代运算是否掩盖收益。','',
'所有处理版均为数学诊断，不是正确 attention。保留原 row_max、score scale/subtract、row_sum、P 转换、O rescale exp、两类 MMA 和全部数据协议；分别固定 O 全跳过和全执行，防止收益来自 O 跳过率变化。','',
'## 两个 shape 的主 kernel 实测','',
'每批预热 10 次，正式 2 次，取 NSYS 主 kernel 设备时间的最小值；不计 host 循环、启动前等待、准备和 golden。普通 NCU 单独捕获；正的“减少”代表改善。','',
'| Shape | O 策略 | 原 exp ms | 删除 score exp ms | 时延减少 | 周期/步 前→后 | 周期减少 | TC active 前→后 |',
'|---|---|---:|---:|---:|---|---:|---|']
for r in rows:
 a,b=r['control'],r['score_mov'];text.append(f"| (1,40,{r['shape'][2]},128) | {r['policy']} | {a['min_ms']:.6f} | {b['min_ms']:.6f} | {r['time_reduction_pct']:.3f}% | {a['cycles_per_W']:.3f} → {b['cycles_per_W']:.3f} | {r['cycle_reduction_pct']:.3f}% | {a['tensor_active_pct']:.2f}% → {b['tensor_active_pct']:.2f}% |")
text+=['','每步的定义为 W=40×ceil(S/256)×ceil(S/128)，对应一个双 Q / KV tile；elapsed cycles/步=SM 平均 elapsed cycles×148/W。该统计是全 kernel 的归一周期，不等于单条 exp 的延迟。TC active 也不同于有效 FA FLOPS/规格峰值。','',
'| S / O | control 两个 ms | 删除版两个 ms | NCU 同次 MHz 前→后 | TMEM active 前→后 |',
'|---|---|---|---|---|']
for r in rows:
 a,b=r['control'],r['score_mov'];text.append(f"| {r['shape'][2]} / {r['policy']} | {a['samples_ms']} | {b['samples_ms']} | {a['MHz']:.3f} → {b['MHz']:.3f} | {a['tmem_active_pct']:.2f}% → {b['tmem_active_pct']:.2f}% |")
text+=['','NSYS 与 NCU 属于不同捕获，不将 NCU 的 MHz 用来精确修正某个 NSYS 样本。两次样本的最小值满足本次测试口径，但不等于长期稳定均值。','',
'## 非目标工作确实保留','',
'源文件只修改 SoftmaxSm100.apply_exp2_convert 的硬件 exp 分支，使用带真实输入输出依赖的 volatile mov.b32。ptxas 消除了该恒等 MOV，最终没有额外运算替代 exp。源级重新编译负责生成合法依赖/scoreboard，避免直接 NOP 掉仍有等待标记的 EX2。','',
'- 完整函数 4048→3792 条指令，唯一 opcode 数量差异是 MUFU.EX2 257→1。prologue 和稳态各删除 128 条 score EX2，保留 local_scale 的唯一 EX2。',
'- 原有 48 条 UTCQMMA、24 条 UTCCP、12 条 TMA load、4 条 TMA store、4 条普通 score LDTM.x32、4 条 LD.RED x32、8 条 P STTM.x8，以及全部 FFMA/FADD/FMUL、128 条 FP8 pack、128 条 BF16 pack 和同步数量不变。',
'- REG128、STACK0、LOCAL0，无 LDL/STL。每个形状重新编译的完整 cubin 必须与门匹配。',
f"- softmax 及其等待辅助段以外，{df['unchanged_other_role_instructions']} 条机器指令字节完全相同；另 {len(df['relocated_control_flow'])} 条相对跳转/调用/返回仅发生代码缩短后的地址重定位。规范化目标地址后语义序列、所有调度控制字段均相同。",
'- softmax 内部有调度和寄存器分配变化，不能声称只从原排程删除固定机器字。实际二进制、目标地址映射和逐寄存器依赖证据保留在 dataflow.json。',
'- 每个 O 策略只对该母本中经结构审计的两个 guard 修改两个字节。全执行仍有每段 64 条 FMUL2、8 条 LDTM.x16 和 8 条 STTM.x16；全跳过只跳条件算术体，原同步、phase 和释放协议保留。','',
'稳态的 64 条 FFMA2 产生 128 个真实 scaled-score 寄存器，删除 exp 后继续供给全部 64 条 FP8 pack 和 row_sum。跨三次迭代的数据流达到相同活跃集合；变化没有进入 barrier 的地址/phase 或 MMA/TMA 地址，最终剩余消费者只有 row_sum 的 STS。外置慢等待分支也参与核查，不只检查直线路径。','',
'## 动态工作量','',
'所有 NCU 报告内实际加载的完整函数机器字节与选定 cubin 一致，canonical source 匹配。每个 shape / 固定 O 配对的 FP8 ops、tensor 指令和 raw TMEM 读写完全相等：','',
'| S / O | FP8 ops | tensor instructions | raw TMEM read | raw TMEM write |',
'|---|---:|---:|---:|---:|']
for r in rows:
 a=r['control'];text.append(f"| {r['shape'][2]} / {r['policy']} | {a['ops']} | {a['tensor_instructions']} | {a['raw_reads']} | {a['raw_writes']} |")
text+=['','12 个 smoke worker 覆盖 S127/257/8065/8193 和 S8193 的三种 O 策略，各 20 次重复均输出有限、逐位稳定；非 skip 的 AOT/强制执行与同臂原生 guard 基线逐位一致。每组原 BF16 输入的完整 hash 相同。原生 control 的分块 FP32 golden 质量门通过；处理版不声称通过正确 FA 的精度门。','',
'直通使被掩码的 -inf 仍可进入 row_sum，分母可能为 -inf、最终输出可能归零；这是明确允许的诊断数学变化。输出归零发生于最终归一化，不代表编译器删除了前面的 P/PV/row_sum，后者由实际机器码、数据流和动态工作量分别验证。处理版不可用于训练或推理。','',
f"{len(obs['rows'])} 个记录均通过原监控或独立的严格空行 schema 复核，其中 {sum(r['original_eligible'] for r in obs['rows'])} 个原始 eligible 为 true。其余原始标签保持；只接受同次有表头空行一致的 GPU0 加 11 个横线、返回码 0、无 stderr/foreign PID，保留完整进程窗口及 1 秒 padding。未改 clock/power、未控制其他进程；采样不是绝对独占证明。",'',
'## 与 exp→max 的区别及解释边界','',
'exp→max 的独立配对实验中，双 shape 的 Oskip 周期增加 1.37%/1.23%，Oexecute 仅减少 0.09%/0.29%。该结果不能作为“exp 全部隐藏”的证据：替代 max 本身消耗资源。本轮保留其他 opcode、删除全部 score EX2 后，应以上表量化收益，不能沿用 exp→max 的近零变化判断。','',
'即使完整 score exp 删除，row_max、row_sum、P 转换/发布、O 校正、输入供给和等待链仍保留，TC 活跃也不会自动达到 100%。收益是整个重新编译依赖链的变化，不是硬件 MUFU 单元吞吐的一项可直接相加百分比；与 row_sum、LD.RED 或 constant-P 的收益不可简单求和。','',
'本批 S510300 / Oskip 中，删除 exp 的周期下降，但 NCU 同次运行频率下降更多，因而周期改善没有转化成时延改善。两个工具的捕获独立；这解释了普通 NCU 内的时间关系，不能将其 MHz 精确归属于 NSYS 的最小样本。只读 clock reason 的本轮证据另见 clock_reason_observation_v1/RESULTS.md，严格限定在对应 NCU profiler/replay 包络。','',
'正确原生 LP-FA4 的独立时延和匹配流水图见累计报告。匹配 TMA 供给、严格 score-load-only 和剩余供给瓶颈仍待完成，本轮不把残余时间唯一归因于 SMEM/TMEM/HBM。','',
'## 证据文件','',
'prepare.py、overlay_v1/score_exp.patch 为源改动；gate.json、dataflow.json 是完整静态/输出门；summary.json 保留全样本；每个目录包含原始 worker、实际 SASS/cubin、NSYS/NCU 报告及 GPU 观测。figures/full_score_exp_comparison.png 和 .svg 为两 shape 的周期与全部时延样本图。驱动审查条件更新的版本记录见 provenance/NOTE.md；GPU worker 未在运行期间修改。','',
f"原版完整 cubin SHA256：`{g['cases']['control/native']['compiled_cubin_sha256']}`。",'',
f"删除版完整 cubin SHA256：`{g['cases']['score_mov/native']['compiled_cubin_sha256']}`。",'',
f"汇总 JSON SHA256：`{sha(H/'summary.json')}`。",'']
(H/'RESULTS.md').write_text('\n'.join(text),encoding='utf-8');print('RESULTS.md written; raw records unchanged')
