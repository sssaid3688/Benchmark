# row_sum冻结后，省下的计算是否变成等待

**短S的局部样本支持“部分被等待覆盖”，不能据此说全部row_sum都被隐藏。** S170100的late窗口，R减少32ns，W增加20ns，R+W只减少12ns。early的对应变化是−28/+8/−20ns。这两个probe批次原监控均可比较。两条差值都来自同CTA同位置、不同launch的8步样本，不是全grid均值。

## 实际局部均值

R为P发布后到sum边界的程序跨度，W为stats-empty等待，T=R+W；全部单位ns。每臂probe只保留最后一次launch。

| S | 窗口 | keep R/W/T | freeze R/W/T | ΔR/ΔW/ΔT | 原probe两臂标签 |
|---:|---|---|---|---|---|
| 170100 | early | 152 / 676 / 828 | 124 / 684 / 808 | −28 / +8 / −20 | 均未观察到外部活动 |
| 170100 | late | 188 / 156 / 344 | 156 / 176 / 332 | −32 / +20 / −12 | 均未观察到外部活动 |
| 510300 | early | 124 / 636 / 760 | 136 / 740 / 876 | +12 / +104 / +116 | keep原UNKNOWN |
| 510300 | late | 180 / 132 / 312 | 148 / 136 / 284 | −32 / +4 / −28 | keep原UNKNOWN |

长S late也观察到R减少、W略增；early却连R都未减少且T变长，不能将这种结果强行解释为计算成本或统一的隐藏比例。它表明不同launch的局部状态、频率、其他角色推进和量化到32ns级的采样都会影响短窗口；具体原因没有由本探针唯一识别。原UNKNOWN另做只读时间窗复核时，也必须保留原记录，不把复核当作精确无干扰证明。

## 为什么freeze后R仍很大

机器码只将66条算术改NOP，原issue位置、stall/wait控制字段和探针点全部保留。因而freeze的R仍有124–156ns等程序跨度，并不代表仍在执行原row_sum算术。R差值反映此固定排程下去掉功能算术后的局部变化，不能把keep的整个188ns直接当成可省掉的成本。

softmax0末尾empty0由corr1推进释放，依赖另一softmax的stats及其上游MMA等事件；freeze同时作用两个softmax角色，改变另一角色的推进。因此观察到W增加支持存在覆盖，但不能唯一归因于softmax0自己的row_sum，也不能把W等同O修正计算时间。源协议详见`../lp_timeline_probe_cpu_v2/STATS_EMPTY_DEPENDENCY.md`。

## 主kernel观测值与探针扰动

每臂10次预热、2次正式主kernel，时长仅NSYS GPU kernel。以下保留全部样本；没有把最后一次probe时间轴绑定到最优样本。

| S | arm | samples ms | 原状态 |
|---:|---|---|---|
| 170100 | off_keep | 253.369012 / 269.564336 | UNKNOWN |
| 170100 | probe_keep | 260.340600 / 274.867160 | 未观察到外部活动 |
| 170100 | probe_freeze | 246.004277 / 259.806249 | 未观察到外部活动 |
| 170100 | off_freeze | 242.044554 / 258.100076 | 未观察到外部活动 |
| 510300 | off_keep | 2528.916941 / 2524.573101 | 未观察到外部活动 |
| 510300 | probe_keep | 2521.371968 / 2532.006693 | UNKNOWN |
| 510300 | probe_freeze | 2416.764195 / 2432.902905 | 未观察到外部活动 |
| 510300 | off_freeze | 2410.377891 / 2414.105907 | UNKNOWN |

原始最佳值的probe/off比值为短S keep +2.752%、freeze +1.636%；长S keep −0.127%、freeze +0.265%。这些是各独立launch的观测，含上述UNKNOWN，不能将负比值解释为探针有加速作用，也不从局部R/W/T中减去统一开销。详细逐点值、每个sum模式自己的扰动和原标签见`analysis_v1/analysis.json`。

## 图和完整证据

`figures_v1/index.html`内嵌两shape early/late四张SVG，可独立打开；每张均另有PNG/SVG。上半图是每个位置keep/freeze的R/W堆叠，下半图给ΔR/ΔW/ΔT；标题/页脚明确局部样本、last launch、原监控标签和诊断范围。图已视觉核对。

`lp_rowsum_h40_evidence_20261202_v1.tar.gz`完整包含八批NSYS/SQLite/worker对象/probe/日志/telemetry、独立smoke和CPU分析，1661954B，SHA256 `d8ef867a591311d7cef300647f616fba2b04650181417cb983064240adc0a5ad`，已本地校验并解到`captured_evidence/`。原结果没有改写。freeze改变最终归一化，始终作为诊断，不是正确FA实现。
