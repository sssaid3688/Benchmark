# B300 MXFP8 FA：ld.red 消融与理论模型工作记录

状态（2026-11-28 更新）：六个 shape 的三变体消融、21 次 golden、独立 arithmetic/MMA/同步标定与混合 SS/TS 验证均已完成。最新周期推导、条件上限和实测比例见 `THEORETICAL_CEILING.md`；详细参数有效性见 `PIPELINE_MODEL_PROGRESS.md`。目前得到 786 cycles 的条件 issue 下界，完整紧上限和实际最大瓶颈仍未证明。下文保留早期推导过程，状态与数值应以上述新报告及审计 JSON 为准。消融结论见 `ABLATION_RESULTS.md`。

## 研究边界

- 基线提交：`dd578affc`（已修复 score/P TMEM 复用和 mask 的 B300 FA）。
- CUTLASS 提交：`2e602843e75100d0e03934efb386b3e1e35d7907`，工作目录无修改。
- 新实验分支：`b300-fa-ldred-model-20261127`。
- 远端工作树：`/workspace/oyhj/Bench/Benchmark_b300_ldred_model`。
- GPU：B300 SXM6 AC，148 SM，CC 10.3；CUDA 13.0.88，目标 `sm_103a`。
- 等头数，B=1、D=128、非 causal、2-SM、QK 与 PV 都为 block-scaled MXFP8，FP32 累加。
- 当前 softmax 的 32 对数值中有 6 对使用 FMA 多项式实现 exp2，其余 26 对使用 MUFU。P 使用静态 scale，不包含动态 P amax。

## 优先实验：有效的 ld.red 对照

| 变体 | 每线程 64 个 score 的加载 | 行最大值 |
|---|---|---|
| ldred32 | 2 × `tcgen05.ld.red...x32.max.f32` | 硬件两个部分 max，再合并 |
| load32_max | 2 × `tcgen05.ld...x32.b32` | 原有四累加器寄存器 max 归约 |
| load64_max | 1 × `tcgen05.ld...x64.b32` | 同上 |

`ldred32` 与 `load32_max` 是主要因果对照，保持相同读取粒度。`load64_max` 另行评估 B200 风格的单次 64 列读取，不能把它与主对照混为一种改动。

三者保留原精度修复、同步、tile、MUFU 分流、P 转换和存储。masked 尾块都在 mask 后重新做寄存器 max，避免让无效 score 参与归约。校验用的输出摘要只在 CPU 上计算，在计时结束后读取 O/LSE，不增加 GPU 内核代码。

### 编译检查结果

只统计固定长度、ResidualMask、IndividualTileScheduler 的实际前向函数，不把所有模板实例混加。该函数含常规 KV 循环及 masked 尾块代码。

| 指标 | ldred32 | load32_max | load64_max |
|---|---:|---:|---:|
| 静态 SASS 指令数 | 4936 | 4968 | 4968 |
| `LDTM.STAT.x32.MAX.F32` | 4 | 0 | 0 |
| 普通 score `LDTM.x32` | 0 | 4 | 0 |
| 普通 score `LDTM.x64` | 0 | 0 | 2 |
| `FMNMX3.FTZ` | 36 | 68 | 68 |
| `MUFU.EX2` | 107 | 107 | 107 |
| FP8 `F2FP` | 64 | 64 | 64 |
| `UTCQMMA.2CTA` | 16 | 16 | 16 |

主 A/B 的 opcode 数量差异恰好是 4 条 load 替换和 32 条 FMNMX3 增量，其他 opcode 计数全部一致；指令重排、寄存器编号仍可能随编译发生变化，因此后续也需用运行时资源信息确认 occupancy。完整静态代码计数不是动态每-tile 计数，不能直接代入吞吐公式。

### 测试协议

1. 精度：H=16、长度 127/129/8192/8193/16385；8193 重复三轮。每个变体与仓库 MXFP8 golden 比较 O 和 LSE，并比较三变体输出字节摘要。
2. 性能：H=16 的 8192/16384/170100/510300，以及 H=40 的 170100/510300。
3. 每个进程预热 10 次，测量 10 次；按 A/B/C、C/B/A 两轮交替，每变体每 shape 共 20 个样本。
4. 取 Nsight Systems 的 GPU 主 kernel `end-start`，排除初始化 kernel、CPU 循环、参数更新、主机启动/等待及统计处理。前 10 个主 kernel 记录仅为预热。
5. 同时报告全部样本、最优值、中位数和两轮波动；主结果按用户要求采用最优值。
6. 启动前确认无其他 GPU 进程且连续空闲 10 秒；运行期间每约 250ms 记录 GPU 进程、频率、功率、温度。出现其他 GPU 进程时停止本实验进程并作废该次，等待空闲重测。有限采样不能排除短于采样间隔的外部任务。
7. 不使用 NCU 重放时长作为性能数据；NCU 仅用于指令数量、资源峰值及瓶颈交叉验证。

## 理论模型：已经确定的部分

参考用户 FAG 文档“逐类统计工作量 / 硬件吞吐”的方法，但不继承旧 FA 文档用实测 TFLOPS 反推的 1428 cycles，也不以期望接近实测为调参目标。

### 统一工作单位

一个 cooperative KV 迭代处理 M=256、N=128、D=128，使用 2 个 SM。折算每 SM 是 M=128：

```
F_tile_per_SM = 4 * 128 * 128 * 128 = 8,388,608 FLOP
T_QK = 2 * 128^3 / 16,384 = 256 cycles
T_PV = 2 * 128^3 / 16,384 = 256 cycles
T_TC_resource = 512 cycles
```

此处每 SM 每 cycle 的 16,384 FLOP 使用稠密 FP8 口径，仍应通过 NCU peak 定义/指令微基准交叉核实。512 是资源占用下界，不能自动视为完整执行链延迟。

Blackwell Ultra 的 FP32 EX2 每 SM 每 cycle 为 B200 的两倍：由 B200 的 16 results 推得 32 results。当前 native EX2 主体工作量：

```
N_EX2 = 128 * 128 * (26/32) = 13,312 results / SM / tile
T_EX2_resource = 13,312 / 32 = 416 cycles
```

416 只包括 score 指数主体，尚不包括条件执行的 row-sum/O rescale 指数。它既不是整个 softmax 的 cycles，也不是指令的依赖延迟。FMA 多项式、max、FP8 转换、row sum、TMEM 搬运、issue 限制和同步链都还需单独核算。

### 峰值与频率口径

NVIDIA HGX B300 数据表给出单 GPU FP8 **9 PFLOPS sparse**，脚注明确 dense 为一半，即 **4.5 PFLOPS dense**。不能用 9 PFLOPS 计算当前稠密 FA 的利用率。

本机观察到的 SM 频率为 2032MHz；若按 148 SM × 16,384 FLOP/SM/cycle 计算，同频峰值为约 4.927 PFLOPS。标称 4.5 PFLOPS 和按当前频率计算的峰值是两种口径，需要分别标注，不能在 cycles 换算中混用。最终推导应首先给出 cycles，再分别映射标称与采样频率。

### 尾块和 waves

两个 CTA 合作覆盖 256 个 query，故 query 实际 MMA 覆盖按 256 补齐；K 方向按 128 补齐。170100 的 M/K 计算覆盖分别是 170240/170112；510300 对应 510464/510336，不能把两方向均当成相同补齐值。

```
clusters = B*H*ceil(SQ/256)
waves = ceil(clusters / 74)     # 148 SM，2 SM/cluster，待本轮 occupancy 确认
useful_FLOP = 4*B*H*SQ*SK*D
model_time = waves * (ceil(SK/128)*T_period + T_prologue_epilogue) / f_SM
```

是否可以忽略头尾项必须结合长度判断；长 shape 的空闲 wave 尾部和边界补齐都很小，不能用它们解释很大的算力差距。

### 必须保留的串行/循环依赖

- QK(k) 完成 → score 从 TMEM 返回 → 两 softmax 组完成读操作的 CTA barrier → scale/max 链 → exp2 → P 转换/写入 → PV 使用 P。
- 实际编译器已交错调度 exp2、转换和 row sum，不能机械地把三个独立饱和吞吐 cycles 相加。
- MMA 发射顺序是预取 QK(k+1)，再做 PV(k)；S/P 双缓冲允许重叠。不能把 QK+softmax+PV 的单 tile 总延迟直接当作稳态迭代周期。
- O 只有一个物理累加缓冲，PV(k) → correction/rescale(k+1) → PV(k+1) 构成循环依赖。max 不变时 correction 可跳过大块 O 读改写，其代价依赖输入和迭代位置。
- 两 softmax 组每组 4 warp，共 8 warp；必须考虑它们共享 SMSP issue、FP32 和 MUFU 资源。单 warp 延迟与全 SM 吞吐不是同一指标。

模型下一步采用“资源下界 + 实际指令依赖 + 双缓冲循环约束”，以独立微基准提供未公开的硬件参数。当前证据不足以给出最终最大瓶颈、理论上限或实测/理论比例。

## 独立参数实验

`primitive_microbench.cu` 测 EX2、FMNMX3、scalar/packed FMA、packed add，以及含明确反馈整数操作的 FP8 转换链。用 1/8 条独立依赖链和 1/4/8/16/32 warp 分开观察依赖延迟与吞吐；多个循环长度做斜率，避免把计时与循环固定成本混入。12 个内核都已反汇编确认保留 `64 * ILP` 条目标指令；EX2 的负号折叠到同一 MUFU 指令，数值保持有限。

`tmem_microbench.cu` 测 load/max 依赖链，下一次 TMEM 地址由上一轮 max 决定，避免把异步发射间隔误当成数据返回延迟。明确包含共同的 SHFL/地址链，不把原始斜率冒充纯 load 延迟；用 1/4/8 warp 和多个循环长度比较。初始化写入使用互不重叠的行/列，不依赖“多 warp 写相同值”的数据竞争。

两组实验都保留输出到 HBM，并需在运行后验证线性、指令数量与结果。它们是推导参数的独立标定，不能把完整 FA 或完整 softmax 的实测 cycles 重新命名为理论 cycles。

### TMEM 微基准的编译干扰修正

最终 SASS 检查发现：仅用 CUDA `#pragma unroll 1` 时，PTX 虽已含 statement-scope `nounroll`，ptxas 13.0 仍将两种 LD.RED 依赖循环展开四次，普通 load 循环保持一次。直接作差会夹带不同的循环控制成本，因此该构建不用于参数标定。

`build_tmem.py` 改用 PTX module-scope `.pragma "nounroll"`，正常保留 O3 优化，生成 cubin，再由 CUDA Driver API 显式加载。`tmem_sass_audit.json` 已核验五种模式都只有一个回边、一个迭代体、两次 clock 读取；目标 load 都处于计时区间内。主机端逐线程检查最终加载数据和 max，错误立即退出。模块级 pragma 的含义来自 [NVIDIA PTX 规范](https://docs.nvidia.com/cuda/pdf/ptx_isa_9.0.pdf) 第 12.1 节。

普通 x32/x64 的 64 元素四累加器 max 微基准每迭代为 33 条 FMNMX3.FTZ + 1 条 FMNMX.FTZ，ld.red32 为 1 条 FMNMX.FTZ 合并两个 max。两次 ld.red32 的地址搬运比普通 x32 多一条 R2UR；这是已记录的编译调度差异，不能把两者原始周期差全部归因于 max 指令。单次 x32 的配对控制没有这项差异。

分析输出区分：ILP=1 的依赖链、ILP=8 的发射间隔、含整数反馈的 FP8 转换链、含 SHFL/地址/循环控制的 TMEM 链。后两种不会直接命名为单条转换或 load 的纯延迟。

## 一手资料

- [NVIDIA Blackwell Ultra datasheet，技术规格及 sparse/dense 脚注，第 5 页](https://dam-cdn.nvd.orangelogic.com/AssetLink/1k0p832eq8r5ca0u5383ie5o4tp3bst1.pdf)
- [NVIDIA：Making Softmax More Efficient with NVIDIA Blackwell Ultra](https://developer.nvidia.com/blog/making-softmax-more-efficient-with-nvidia-blackwell-ultra/)
- [NVIDIA：Inside NVIDIA Blackwell Ultra](https://developer.nvidia.com/blog/inside-nvidia-blackwell-ultra-the-chip-powering-the-ai-factory-era/)
- [NVIDIA CUDA Best Practices：Instruction Optimization](https://docs.nvidia.com/cuda/cuda-c-best-practices-guide/index.html#instruction-optimization)
- [NVIDIA PTX ISA：tcgen05.ld](https://docs.nvidia.com/cuda/parallel-thread-execution/index.html#tcgen05-instructions-tcgen05-ld)

FAG 参考原文的提取版在本地 `reference_extract/BenchMark性能分析报告_二阶段.txt` 第 604 行起。旧 FA 模型原文在 `reference_extract/BenchMarkT+3理论性能分析简化版.txt`，其中 1428 cycles 来自实测反推，本次不采用该数值。
