# Loader 的 local-memory 依赖与理论周期

日期：2026-11-28。新增 126 组独立测试全部通过。结论是：在本次小工作集、整 warp 合并访问条件下，普通 `LDL.64` 的依赖读取增量为 **30 cycles**。把这个条件参数代入原生 loader 后，结果等待被已有指令间隔覆盖，loader 内部循环下界仍为 **258.25 cycles/KV tile**；整体 FA 条件界仍为 786。

这没有证明 loader 在完整 FA 中一定不是瓶颈：TMA 读取/完成、缓存受扰和跨角色 slot 返回尚未全部纳入。

## 为什么补测这一项

原生 `0xe340:0xf900` loader 稳态展开覆盖四个 KV tile，共 348 条 warp 指令；其中有六条 `LDL.64`、两条 `LDL.LU.64`、两条 `STL.64`、八次 slot-ready 检查及十六条 TMA load。此前只将每 tile 平均 87 条指令计入 issue 工作量，没有单独计算这条结果等待链。

local-memory 是线程私有地址空间，不能看到 `LDL` 就把它当作一次 HBM 访问。PTX 将 `.lu` 描述为 last-use 缓存提示；实际编译结果仍需检查。[NVIDIA PTX ISA：local state space 与 cache operators](https://docs.nvidia.com/cuda/parallel-thread-execution/index.html#cache-operators)

## 编译审计先于运行

第一版探针只用每次读取的低 32 位作为下一次地址。ptxas 将多数 64-bit load 缩成了 32-bit，审计拒绝了该版本，没有启动 GPU。源文件、二进制和 SASS 保存在 `local_load_static_rejected.tar.gz`。

修正后，每次读取的高 32 位参与 checksum，低 32 位参与下一次地址依赖；两个部分都在主机侧校验。编译器把两次加法合并成一条 IADD3，但所有目标读取均保留为 `LDL.64`，这一变化已计入指令模型。

另发现 PTX 默认、`.lu`、`.cg` 三种写法生成了完全相同的 native 指令。因此只测默认模式，**没有把它们称为缓存策略消融，也没有把结果用于原生 `LDL.LU`**。

最终三种链长的静态结果：

| 每轮读取数 | 循环指令数 | LDL.64 | checksum IADD3 | 额外地址复制 |
|---:|---:|---:|---:|---|
|32|51|32|16|无|
|64|99|64|32|无|
|128|196|128|64|1 条，编码间隔 6 cycles|

每条 load 的输出低位确实是下一条 load 的输入地址，循环末尾也接回开头；循环内没有 spill store 或函数调用。64 链长的整个 device kernel 与先前探针逐指令一致。运行副本 SHA256 与审计二进制一致，无内嵌 PTX fallback。本轮没有 NCU 插桩，也没有宣称另行读取了设备内存中的加载后 SASS。

## 测量与独立留出验证

使用 512 threads/CTA、179632 B dynamic shared memory。目标配置仅 warp13 活跃，每个 lane 读取相同栈偏移以保持原生 spill 的合并访问；payload 高位各 lane 不同，用于发现跨线程错误。链长不是 FA tile 数，不含 FA 的 softmax 或实际性能输入。

每配置预热 10 次、记录 10 次，顺序正反两遍。计时为 kernel 内 clock64 区间，主机循环、启动、复制和检查在区间外。每次 launch 均检查最终地址、64-bit payload、所有高位的 checksum、非活跃线程零输出和时间范围。

第一组为 72 个配置：1/4/8 warp × 2/8/16/64 slots × 32/128/512 轮 × 两个顺序。第二组为 54 个配置：单 warp × 32/64/128 链长 × 2/8/16 slots × 三个轮数 × 两个顺序。合计 2520 次 launch 全部通过；采样监控未发现外部 GPU 进程。

第二组 18 条“时延对循环次数”拟合结果完全一致：

| 链长 W | 每轮增量 cycles | 一次性截距 | 留出 128 轮的残差 |
|---:|---:|---:|---:|
|32|971|101|0|
|64|1931|101|0|
|128|3857|101|0|

使用 32 和 512 轮作端点、128 轮留出。再只使用 W=32/64 求每个新增依赖读取的增量：

`L = (1931 − 971) / (64 − 32) = 30 cycles`。

共同循环开销为 11。W=128 的额外复制有经过审计的 6-cycle 编码间隔，因此留出预测为 `128×30 + 11 + 6 = 3857`，与两个顺序、三个小工作集的结果全部一致。

逐指令循环图得到 `30×W + 7`，W=128 另加 6。它与每轮实测之间共同的 4 cycles 尚未单独归因；没有把这 4 cycles 指定为 FA 的分支或等待延迟。30 是这组独立实验的条件依赖读取参数，不能推广成所有缓存状态下的普适延迟。

工作集扩大时，4/8 warp 的复合时延上升，部分留出点不再符合固定线性截距；这些配置保留为控制结果，没有用于标定 30，也没有据此宣称某个特定缓存层的延迟。完整原始样本见两个 `try0.results.json`。

## 代入原生 loader

`loader_cycle_bound.py` 仅使用 native SASS、独立 ready-check 61 cycles 和本次普通 LDL 30 cycles，未知成本取乐观值 0。

| 组成/结果 | 数值 |
|---|---:|
| 四 KV 展开的编码 issue 间隔和 |564 cycles|
| 加入 ready-check 依赖后的循环界 |1033 cycles / 四 KV|
| 再加入普通 LDL 30-cycle 结果依赖 |1033 cycles / 四 KV|
| 每 KV 的条件内部循环下界 |258.25 cycles|

这里没有将每条 load 的 30 cycles 直接累加，因为它们与中间地址准备、其他独立指令重叠。图中的新增普通 LDL 等待被已有间隔覆盖。TMA 参数的敏感性表明确标为假设值；其中任何一行都不是新的硬件标定。

当前仍缺 loader/TMA 与 MMA 的 slot 反馈闭环、TMA 参数读释放与完成、local store/LU 及受扰缓存成本。最大循环图只跟踪最后一个语法 scoreboard setter，省略更早的未完成请求，保持乐观。258.25 因而是一个内部循环下界，不能用它断言完整 loader 的实测时延。

复核入口：`audit_local_load_static.py`、`audit_local_load_widths.py`、`analyze_local_load.py`、`single_loop_bound.py`、`loader_cycle_bound.py`。模型构造没有读取 FA 时延或 TFLOPS 文件。
