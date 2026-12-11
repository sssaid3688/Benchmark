# B300 原生 LD.RED 全面组件消融

目标保持为用户要求的完整根因分析，不以某一次微基准或某个循环的小收益代替完成。

## 需求与验收

| 需求 | 实验和证据 | 当前状态 |
|---|---|---|
| 最新 LD.RED 基线 | 远端提交、源码/二进制 SHA、实际加载机器码、baseline golden | HEAD b6f51a5df；多组 golden、完整加载机器码核验通过 |
| row_sum 独立消融 | 原生机器码目标行累加指令替换，其他字节不变；动态路径混杂审计 | 算术 pilot 和 O 策略 2×3 对照完成；固定全跳过/全执行后仍约 6% 收益 |
| row_max 独立消融 | 必须处理 LD.RED 内部 max 和合并，不沿用只作用软件 max 的旧宏 | 固定 max 出口的 merge/update/LD.RED 三级对照完成；未见稳定执行负担收益，不能排除原依赖延迟 |
| exp 独立消融 | 硬件 MUFU、软件多项式、输入仿射、online rescale 分开；依赖/控制检查 | 全硬件 exp 精度/性能完成；软件多项式匹配出口对照完成；非有限硬件探针已拒绝计时 |
| P 转换与 TMEM 读写 | 保持下游输入有效、其他指令存活，区分转换计算与数据流量 | 前 16/32 pack 完成；全 32 pack 静态通过、GPU 待测；保留 score v1 被 DCE 拦截，v2 完整数据流/循环/资源审计通过、GPU 待测 |
| O correction | 分开 vote、EX2、scale arithmetic、TMEM load/store；保留同步的对照 | 64 FMUL2 算术 pilot、原版固定策略对照完成；简化流水的 9 臂策略对照已准备 |
| softmax→add | 保留原生数据路径/同步；显式记录改变 correction 分支的混杂；用控制组消除 | 编译和 40 个 smoke 通过；真实量化 V/SFV 的 CPU oracle 部分通过，外部任务中断后待续 |
| 只保留两次 MMA | 原生 tile、TMA、scale、输出的阶梯简化；另做预载独立 MMA 容量对照 | 常量 P 的原生框架 bypass 已编译并通过 smoke；完整 oracle/性能待独占窗口 |
| 流水重叠 | 有界采样或事件时间线，扰动量基线检查；关键阶段等待/完成间隙 | tile 8..23 图完成，探针增时 10–15%；tile 128/1024 已编译且独立 runner/analyzer 已准备 |
| SMEM/TMEM/HBM/发射/占用辨别 | 普通硬件计数＋逐资源受控对照，不能只用低DRAM利用率下结论 | native S170100 compute 报告有效；其余 7 个普通计数器报告已准备；总归因未完成 |
| FP16/BF16 FA4 与 MXFP8 对比 | 区分dense峰值口径、实际频率、非MMA成本与双Q/O流水差异 | FA4_COMPARISON.md 已结合当前实验；待简化流水结果完善 |
| 优先验证 softmax × O body 组合 | 原 softmax/oneadd × O全执行/全跳过；未插桩性能、普通TC计数、各组合early/late流水图 | 九臂性能脚本已准备，新增组合timeline与5臂counter准备中；见PRIORITY_COMBO_PLAN.md |
| 官方 LP-FA4 本机对照 | 固定提交，按README隔离环境，B1/H40/S170100及510300/D128、非因果、主kernel时延与实现比较 | repo及隔离环境已准备，GPU JIT/精度/性能待独占窗口 |
| 完整可追溯结论 | 原始日志、全样本、机器码diff、有效性限制、最终中文文档 | 持续更新 |

## 固定协议

等头数，D=128，2-SM，维持原 native LD.RED/MUFU 分流/PSTATIC。先用 H16/S8193 和 S170100 诊断，关键结论再覆盖 S510300 及 H40 长 shape。baseline 跑小规模非对齐 golden；故意破坏数学的诊断不声称精度正确。

性能预热10次，每组10个正式样本，正反顺序；使用 NSYS GPU 主kernel时间，不把host loop/launch gap算进去。同时保留中位数、最优值、频率/功耗、原始trace。GPU出现外部任务即停止自有测量并作废，不杀其他进程。

第一层采用原生 SASS 改写，目标是保证其他机器码、PC、资源配额、同步不被编译器删除。NOP版本仍保留issue槽和调度字段，只测试目标运算/数据依赖消失的效应；不能等价于完整移除组件。第二层允许缩短指令流/源码重构，但必须审计保留操作的指令及动态次数，再用两层证据共同归因。

普通 NCU 指标用于硬件诊断及加载模块核验，记录实际 replay pass 数；当前有效 compute 报告为 5 passes，不把其 profile 时延替代 clean 性能。不启用曾失败的 globaltimer＋SourceCounters 路径；不设置全局 CUDA_DISABLE_PTX_JIT，以免前处理模块加载失败。原生函数完整机器码必须在每个对应报告内唯一匹配。

## 当前进度边界（2026-12-01）

已完成结果分别在 `PILOT_RESULTS.md`、`CORRECTION_POLICY_RESULTS.md`、`ALLHW_EXP_RESULTS.md`、`EXP_AND_MAX_RESULTS.md`、`timeline_results.md`。这些结果来自外部频率实验开始前的有效测量批次。

另一目录 `/workspace/dyy/b300_frequency_bench` 正在持续启动不同阶段并改变 GPU 时钟。短暂 utilization=0 或某个子进程结束不足以构成独占窗口。自有 GPU 运行已停止；受干扰的 oracle 尝试独立保留，不进入结论。等待外部实验整组结束或用户安排窗口，再恢复测量；不终止其他任务，不抢占其锁。

恢复后先确认时钟/功耗状态，再在同批次内比较 native 与处理臂。按用户新增优先级，先补全常量 P oracle、简化softmax与固定 O 策略的组合性能、普通TC计数及组合流水图；随后完成官方LP-FA4两个H40长shape实测，再补完整P pack、TMEM读取和其余资源对照。其他CPU编译、机器码审计和证据整理可继续。尚不能宣布“算力利用率低的唯一原因已确定”。

## 因果解释规则

1. 去掉某段后不加速，不单独证明该段不在瓶颈上：可能有重叠、另一个等长瓶颈、保留NOP/等待或混杂。
2. 去掉 softmax 改变P、row stats、correction触发率。要把数学输入变化与执行开销变化分开。
3. 仅QK/PV仍慢时，继续拆预加载/原生TMA、TMEM交接、scale copy、commit/wait和调度；不能直接归因HBM。
4. 所有大幅收益先检查 MMA 次数、tile 数、TMA 数据量、输出写回是否仍在，防止编译器把工作一起删除。
5. 比较利用率使用对应精度的dense峰值；诊断探针的等效TFLOPS不是有效attention算力。

论文依据：[FA4 §2.2、§3.1](https://arxiv.org/html/2603.05451v1)。论文强调 BF16 两个 Q/O tile ping-pong 和非MMA成本；当前MXFP8程序一个Q tile/CTA、两个softmax组分N，不能直接用峰值倍率或EX2倍率推断整核加速。
