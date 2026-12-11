# LP-FA4 exp68 与 P pack：两个 H40 shape 的实测

root完成12组测试；本代理只读汇总和归档。每组预热10次、正式2次，表中取这2次NSYS主kernel时延的最小值。初始化、JIT、量化、CPU循环、等待和输出检查不计入时延。12组均在其whole-process采样中未观察到外部GPU任务，配置时钟/功率稳定；这不是独占证明，也不代表全局最优。

|shape|固定O策略|keep (ms)|exp68 (ms)|exp68时延下降|packzero32 (ms)|packzero32时延下降|
|---|---|---:|---:|---:|---:|---:|
|(1,40,170100,128)|全skip|247.781450|240.728622|2.8464%|236.446233|4.5747%|
|(1,40,170100,128)|全execute|301.801457|293.873796|2.6268%|289.383542|4.1146%|
|(1,40,510300,128)|全skip|2434.658732|2408.998001|1.0540%|2334.494111|4.1141%|
|(1,40,510300,128)|全execute|2853.388626|2785.388408|2.3831%|2751.612659|3.5668%|

表中百分比为时延下降 `1 - variant/keep`；相同工作量的吞吐增幅略大，分别为exp68的2.9298%、2.6976%、1.0652%、2.4413%，packzero32的4.7940%、4.2912%、4.2906%、3.6988%。机器可读摘要保存两种百分比，避免混用。

exp68仅删除68/128条稳态score exp的功能工作，保留60条score exp、acc_scale exp和全部原stall/scoreboard排程。packzero32把64条F2FP替成32条MOV零+32条NOP，P的TMEM写入量和row_sum计算保留。两者均改变FA数学；有限和确定性诊断门通过不代表精度正确，实际误差见 `LP_SOFTMAX_COMPONENT_GATES_AND_LIMITS.md`。

O策略已固定，表内变化不会来自O条件体跳过率上升。但exp68保留原排程，不能用其1%–3%的时延下降证明完整exp链已隐藏。packzero32也改变Tensor Core操作数切换活动与功耗；进一步解释必须结合配套普通counter的实际频率、MMA数量与归一active周期。此表不将其所有变化归因于转换指令本身。

12组原始证据保存在 `lp_softmax_component_perf12_v1.tar.gz`，包含156文件、解压13264984字节，压缩2690489字节。SHA256：`60e89b13ced2784120d7cbf7b42d332d0c39bc6e33be0128110e0e9ee39f007d`。本地 `lp_softmax_component_perf_local_v1/verification.json` 已逐member验证大小及SHA；原文件未被修改。完整2次时延、监控、NSYS、AOT对象和来源信息都在包内，简表为 `lp_softmax_component_perf_summary.json`。
