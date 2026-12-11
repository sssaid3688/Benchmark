# oneadd 的 score 读取旁路：独立诊断准备

这是原oneadd之上的下一层诊断，不是正确FA实现。源码只在稳态把score TMEM→register复制替换为全片段显式`0.0`初始化；首KV保持原处理，后续已有的128个volatile scalar `+1`及FP8转换调用不变。最终P、O和归一化有意改变，不以原FA精度作为pass条件。

两个独立副本为`oneadd_keep_loads`和`oneadd_zero_bypass_score`。control完整复制当前已测oneadd，要求其实际cubin和输出逐字等于父smoke。只有旁路副本的`cute/flash_fwd_sm100.py`改变。原oneadd/upstream及其gate不修改。

## 保留边界

源码中的S-ready wait仍在初始化之前，qstage2 TMEM load fence和score-drain named arrive仍在之后。scale=1/stats发布、sequence wait/arrive、FP8转换、P TMEM stores/fence/P release、末尾stats-empty acquire全部原样。MMA、loader、correction、softmax_loop函数字符串逐字不变；同步/复制callsite的源码顺序保持。

这保证的是**源码改动范围**，不能预先证明编译后每条指令都保留，更不能证明运行时QK工作量不变。即使QK结果不再被softmax读取，也必须保留并验证它的原始MMA和完成握手。

该层仍包括loader/TMA、QK/PV scale搬运、P写、统计和correction握手、tile调度与最终输出，不应称“硬件只执行两个MMA”。它用于逐层逼近两MMA之上的残余限制；每层保留和删除的工作均需明确记录。

## 常量折叠和防DCE门

原oneadd helper有LLVM `has_side_effects=True`，但这不能保证ptxas不会对常量零输入做折叠。没有为了制造opaque zero而加入clock、额外SMEM/GMEM读取或新ABI；这些操作会引入额外工作，使对照更难解释。

smoke在导出实际cubin后查找真正的softmax uniform loop backedge，不能把out-of-line等待返回误识别成循环。候选窄对照必须满足：

- 首KV的4次`LDTM.x32`仍在；steady的4次消失，全函数x32从8变4。
- steady仍有128次scalar ADD、64次原FP8 pack、4次`STTM.x8` P写，以及原等待/arrival数量。
- 全函数MMA静态数量等于control；下一步再逐条识别QK/PV指令及参数，不能仅以总数定论。
- 新的逐score数据流审计证明零初始化→ADD→转换→P写，没有未初始化寄存器、旧迭代值或错误的数据路径。

上述静态结构不足时，`strict_static_add_pack_shape_retained=false`，结果明确归为**常量score及算术可能同时被删除的更宽诊断**，不能称纯TMEM读取消融。即使静态结构满足，也保持`performance_ready=false`，等待新DFA、actual-loaded身份和动态计数门。

## 动态工作量验证计划

保持相同输入、B1 H40 D128、同S和同O策略。优先固定O全skip进行比较，避免O body比例变化混淆；独立execute可作为后续补充，不直接复用父guard PC。

1. 实际NCU导入的loaded SASS/函数字节匹配本次新cubin；识别QK和PV两组MMA，静态总数保持只是第一关。
2. 两个S分别比动态FP8 ops、tensor instructions：应与matched oneadd完全一致；否则不能声称只留下原有两MMA工作。
3. 检查TMEM LDT减少、P/STT和O策略对应工作保持；HBM/TMA/SMEM读写计数另与control核对，不能把所有变化都归于score读取。
4. 并列报告NSYS主核时长、NCU cycles、有效SM频率、monitor标签及资源/spill。常量P改变操作数切换、寄存器调度和功耗行为，时间差不是孤立score-load指令延迟。

逻辑payload模型：每logical dual-Q tile每KV的score读取为`256×128×4=131072 B`；仅删除steady，所以预期删除`131072×C×(N−1)`，其中`C=40ceil(S/256)`、`N=ceil(S/128)`。保留首KV`131072×C`。这只是逻辑payload，NCU raw计数的粒度需独立核对，不直接乘先前其他TMEM指令拟合的256来宣称真实流量。

## CPU完成状态与实际入口

builder已在远端纯CPU构建两副本并验证AST/逐文件SHA；独立review确认首KV、S-ready、S-drain、P/stats/correction边界未误改。smoke默认plan入口和py_compile通过。循环识别已用实际oneadd SASS核验，准确得到128ADD/64cast/4Pstore/4scoreload；没有用该旧代码假装新bypass已编译。

主任务可执行独立H40S8193 smoke，两个arm各在单独受监控进程中运行，量化输入SHA对齐父oneadd，检查finite、repeat、AOT roundtrip和导出结构；它不自动安排性能或计数器：

```bash
python3 /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_bypass_score_cpu_v1/run_smoke.py --run --out-dir /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_bypass_score_cpu_v1/smoke_v1
```

不带`--run`只显示计划。CPU构造器可用`prepare_overlay.py --check-only`重新核对既有副本；不要对已存在输出目录重复`--write`。本子任务没有运行GPU；实际运行状态由smoke结果文件及主任务记录确认。

完整CPU源码归档`lp_bypass_score_cpu_source_20261202_v1.tar.gz`为794980B，SHA256 `0f6fba684633b6a4bea976caf641521efeee4702a72cec33f418d428a37ffa09`，已下载本地校验。Windows核对源码编码需使用`py -3 -X utf8 .../prepare_overlay.py --check-only`；远端Linux默认UTF-8已PASS。归档保存创建时的README，后续说明补充保存在当前文件，不更改冻结代码或manifest。
