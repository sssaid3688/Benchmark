# 保留 MMA 的 constant-P 残余流水对照

这是 `lp_bypass_score_cpu_v1/smoke_v2` 实际编译产物的独立固定 O 实验。它是更宽的 constant-P 诊断，**不是仅删除 score load 的消融，也不是正确 FA**。原有 SW32、oneadd 和 sourceguard 文件、运行门均未改动。

源码给稳态 score 显式填零，再调用既有 add/FP8 转换。实际编译器把稳态的128条add和大部分FP8转换一起常量折叠，所以 `strict_static_add_pack_shape_retained=false` 是如实记录的结果，并非正确FA精度失败。首KV原算法继续保留。

| 实际稳态循环 | oneadd keep loads | zero bypass / constant-P |
|---|---:|---:|
| 完整指令数（包含回边） | 235 | 63 |
| score LDTM.x32 | 4 | 0 |
| scalar add | 128 | 0 |
| FP8 pack | 64 | 1 |
| P STTM.x8 | 4 | 4 |
| TRYWAIT / BAR.ARV / fence | 2 / 3 / 2 | 2 / 3 / 2 |

实际 CPU 审计验证4个P store全部来自FP8(1)的常量位模式；48条MMA机器码与keep逐条全等，24条UTCCP、12条TMA load、4条TMA store和18条UTCBAR也逐条全等。REG128、STACK0、LOCAL0及cubin资源声明相同。**静态保留不能替代动态运行计数**：两个长shape仍必须通过实际FP8 ops与tensor instruction count的门。审计见 [实际v1二进制审计](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_bypass_score_cpu_v1/actual_v1_audit.json)。

## 新 O guard 由实际结构识别

| parent | stage0 guard → target | stage1 guard → target |
|---|---|---|
| oneadd_keep_loads | `0xbf00 → 0xc440` | `0xc4e0 → 0xca20` |
| oneadd_zero_bypass_score | `0xb440 → 0xb980` | `0xba20 → 0xbf60` |

每个条件体必须恰为83条指令：2 R2UR、8 LDTM.x16、64 FMUL2、8 STTM.x16和1局部fence。审计还验证stats同步、scale读取/比较/ballot、两个Q stage、N−1内循环及persistent外循环；没有把旧PC硬套到新代码。

每个parent生成native/skip/execute三份cubin。skip/execute仅改变两处分支谓词字节，其他机器字、调度控制和资源完全相同。两parent本来都发布acc_scale=1，所以**四个固定O变体均要求与各自同进程source baseline逐位相同**；这只证明诊断内部一致，不证明FA数学正确。

## 冻结产物

| 文件或产物 | SHA256 |
|---|---|
| 原zero-bypass cubin | `3a71e5b459f4ffbc0b07456dce3514cdd830111af6de9d72e6cd95b7be90a29c` |
| 原zero-bypass完整函数 | `09dcd55b5c5a1330802dceffbde6aab54189b437982ee73dc6e1fc9f47be2bb8` |
| `prepare_lp_bypass_guard_patch.py` | `7a05c3cb93edf1f36afa5c6c36d64267a6dd9b23faf8821516dc765b9de7543d` |
| `run_lp_bypass_guard_policy.py` | `608c0da215dadd1a3e29ef834ccddcc06788d25dace91b3543b73e511aa4638e` |
| `lp_bypass_guard_artifacts_v1/manifest.json` | `3107739a27a035e22ad1691812ca86e27946c06b242c547049986c914c92b790` |

完整原包与编译AOT来源为 `lp_bypass_score_cpu_v1/overlay_v1`、`lp_bypass_score_cpu_v1/smoke_v2`。所有run默认只输出计划，显式`--run`由主任务统一排GPU；本准备过程没有GPU启动。

## 运行顺序与门

parent取`oneadd_keep_loads`或`oneadd_zero_bypass_score`，policy取`skip`或`execute`。先q8193四组smoke，再四组identity；随后两个H40长shape各四组NSYS性能，最后固定skip的两parent×两shape普通counter。

在远端实验根用LP环境Python：

```bash
PY=/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201/.venv-cu13/bin/python
$PY run_lp_bypass_guard_policy.py --phase smoke --parent-arm oneadd_zero_bypass_score --policy skip --out-dir lp_bypass_guard_smoke_oneadd_zero_bypass_score_skip_v1 --run
$PY run_lp_bypass_guard_policy.py --phase identity --parent-arm oneadd_zero_bypass_score --policy skip --out-dir lp_bypass_guard_identity_oneadd_zero_bypass_score_skip_v1 --run
$PY run_lp_bypass_guard_policy.py --phase perf --parent-arm oneadd_zero_bypass_score --policy skip --sequence 170100 --out-dir lp_bypass_guard_perf_oneadd_zero_bypass_score_skip_170100_v1 --run
$PY run_lp_bypass_guard_policy.py --phase counters --parent-arm oneadd_zero_bypass_score --policy skip --sequence 170100 --out-dir lp_bypass_guard_counter_oneadd_zero_bypass_score_skip_170100_v1 --run
```

其他parent/policy/S替换同名参数。默认smoke/identity目录不带S后缀，路径分别为`lp_bypass_guard_smoke_${parent}_${policy}_v1/smoke.json`与`lp_bypass_guard_identity_${parent}_${policy}_v1/identity.json`；性能/counter目录带S。使用新目录，保留已有证据。

每个shape独立编译并导出当前host.o，必须匹配该parent的完整q8193 cubin，才替换已审计的两个字节；不复用其他shape的host启动元数据。新smoke与actual-loaded NCU门绑定本runner、source gate、patch manifest、完整函数SHA。NSYS仅捕获2次主kernel，10次预热在capture外；NCU采用10项普通指标、只选1次launch、clock control none，不包含globaltimer。

读取删除会降低TMEM LDT；P store仍需保持，QK/PV的动态MMA工作量必须保持。变化同时包含score读取、128条add与大部分pack成本，不能把最终时延差解释成单纯score-load成本。独立短批的实际频率、全部样本和NCU周期也必须一起报告，不能把TC/TMEM activity比例当作互斥服务时间或硬上限。
