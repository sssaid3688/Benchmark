# TMEM模型更正：固定O策略的实测差分

2026-12-02。四份普通NCU报告由主代理运行，本报告只做CPU读档和精确算术。此前将scalar stats按bulk统一因子换算所得4.550457%/2.278541%已被反例推翻，旧假设及预测保留在 `TMEM_MODEL.md`、`TMEM_MODEL_AUDIT.json`，不再作为结论。

## 不依赖raw单位的结果

所有policy实际加载函数身份验证通过，MMA硬件operation和instruction数与baseline一致。取相同shape/输入的selected-kernel计数：

| S | 策略 | raw LDT | raw STT |
|---:|---|---:|---:|
| 170100 | 全跳过 | 18396134400 | 4807577600 |
| 170100 | 自然 | 19077844416 | 5489287616 |
| 170100 | 全执行 | 36482432000 | 22893875200 |
| 510300 | 全跳过 | 165401821440 | 43247786240 |
| 510300 | 自然 | 167839062848 | 45685027648 |
| 510300 | 全执行 | 328178581760 | 206024546560 |

用`(自然−全跳过)/(全执行−全跳过)`计算，读方向和写方向得到**完全相同的精确分数**：

- S170100：**3.769207115%**。
- S510300：**1.497290770%**。

这表示O correction body的数据工作量相对于全部执行的比例，不是全CTA事件比例，也不是耗时占比；完全不需要先判断raw单位或给scalar stats定标。长shape的监控含UNKNOWN（某次query不足、未观测到foreign活动），原记录保留。NCU时延和TC活跃率只作诊断，不替换NSYS性能数据。

## 旧模型哪里失败

`C=40*ceil(S/256)`，`N=ceil(S/128)`，`W=CN`。旧预测相对于全跳过实测在读写两方向都少`4C(N−1)`个raw：短141299200，长1271693440。由于误差两方向相同，之前用读减写消去未知量的方法无法发现它，导致把这部分raw误归到自然O correction。

全执行减全跳过的增量仍与完整O读/写逻辑数据量精确满足`131072C(N−1)/Δraw=256`。这是**bulk O差分**的实证换算；不能据此把scalar x1 stats也按同一系数转换成物理字节。

只在raw计数层面分解全跳过：P bulk写的部分扣除后，stats余量是`8C(N−1)`raw，而旧模型使用`4C(N−1)`。如果为了列等效表而乘bulk的256，它表现为2048C(N−1)“计数等效字节”。该数不是已证明的真实数据payload。

## 源码和SASS没有重复搬两份stats

原源码 `flash_fwd_sm100.py:2980–2985` 选择 `St32x32bOp(Repetition(1))`，3421–3426每非首步每线程仅把一个acc_scale写入一次；3518–3523选择对应 `Ld32x32bOp(Repetition(1))`，3608–3615每stage只读一次scalar scale。双Q共8个warp，每warp32个FP32，因此单方向logical payload仍是1024C(N−1)B。

实际baseline SASS有一个共享softmax稳态scalar store点：PC0xa7a0 `STTM tmem[UR10], R152`；correction两个stage分别在0xc760和0xcd40使用单寄存器`LDTM R53, ...`。未发现第二份统计写/读可解释“源码搬两倍”。Bulk correction则为x16系列load/store，指令粒度不同。

NVIDIA PTX对`.32x32b`的定义是一个warp访问32个Tensor Memory lane，每lane读取/写入32×num bits；num=1对应每warp128B逻辑数据。该文档支持logical payload计算，**并没有定义这里NCU metric的最小计数粒度**。[NVIDIA PTX ISA 9.0](https://docs.nvidia.com/cuda/archive/13.0.2/parallel-thread-execution/index.html#tcgen05-matrix-fragments-shape-32x32b)

本机metric catalog将`sm__mem_tensor_reads_op_ldt`标为byte，描述只说tensor-memory reads LDT/LDTM；未提供scalar最小事务/归一化公式。当前观测与“x1每warp128B按256B等效粒度计数”相容，但这仍是待验证解释，不是官方定义或物理传输量结论。若需要进一步确认，应独立比较已知次数的scalar x1、x2与bulk x16微基准；当前不为此新增GPU任务。

## 原始证据

`guard_counter_evidence_v1/lp_guard_counters_{skip,execute}_{170100,510300}_v1/`保存四份完整NCU报告、CSV、实际SASS、对象、运行元数据与telemetry。压缩档660167B，SHA256 `3e6f62449f30e46f59fc3fe5866f8bee86be1d60b4b261446f60be2691d48975`。`TMEM_FIXED_COUNTER_AUDIT.json`保留每份result SHA、原监控标签、精确分数和两套模型区别。
