# 等待参与线程与 EX2 结果依赖复核

日期：2026-11-28。LD.RED 主消融结果没有改变；本轮检查两项可能遗漏的理论成本。没有从完整 FA 时延或 TFLOPS 反推参数。

## 结论

1. 原生 MMA controller 的四处 pipeline 等待处于整 warp 控制路径；单 elected lane 的指令选择位于局部 MMA/copy/commit 辅助函数中。不能把旧探针 elected-lane 最终等待的较大截距直接计入原生 FA。
2. 新的同二进制对照证实，改为整 warp 最终等待后，四次中间通知引起的较大固定时差基本消失。长流服务斜率仍约为 512 cycles/QK+PV 对。
3. 把已经独立标定的 EX2 14-cycle 结果延迟加到原生 SASS 的 32 条无条件结果依赖边，循环界仍是 772 cycles，softmax phase 的已证明下界仍是 779 cycles。整体条件界仍是 786 cycles。

这不是完整瓶颈已经收敛的结论。特别是通知流实验仍没有复现逐 tile phase 重用、两 CTA 的 softmax/校正反馈和 TMEM 竞争。

## 1. 原生等待的参与范围

`kernel/sm100_fmha_fwd_kernel_mxfp8_pvmx.hpp` 的 `role == WarpRole::MMA` 分支在 leader CTA 中调用整个 `mainloop.mma(...)`；该调用外没有 elected-lane 条件。mainloop 的 K、V consumer wait、correction acquire、S acquire 位于该 warp 路径内。

对应 native SASS 首次等待为 `0x2870`、`0x2e00`、`0x2f60`、`0x2fa0`。局部 ELECT/BSYNC 控制 copy/MMA 辅助路径，并没有把这四个等待包在一个 elected-lane 大循环里。这是源码和静态 SASS 证据；本轮没有宣称收集了原生 FA 的动态 active-mask 计数。

## 2. 同一二进制、只改变最终等待参与 mask

`mma_wait_width.cu` 采用 2 CTA、每 CTA 512 threads、179632 B shared memory、512 TMEM columns；QK 为四条 SS K32 MMA，PV 为四条 TS K32 MMA。使用固定、互不重叠的累加器和只读 TS 输入。

- 同一 runtime `wait_mask` 为 `0x1` 或 `0xffffffff`，控制最终等待的参与线程；两种模式使用同一份已审计 SASS。
- VOTE 记录起始 mask 和实际等待 mask。每次 launch 检查起始为全 warp、等待 mask 与请求一致。
- runtime flags 为 0 或 7，控制每对 QK/PV 是否发出四次中间通知；multicast mask 固定为 3。
- 原始编译器给通知 mask 准备指令加了谓词。共同基线取消八处准备指令的谓词，保持控制字、位置和所有其他指令不变。因此 flags 对照不混入 mask 准备工作的变化。
- 原始与修订二进制都无内嵌 PTX；运行副本 SHA256 与静态审计对象一致。没有使用 NCU SourceCounters，没有宣称额外验证了设备内存中的加载后 SASS。

两次顺序反转 × 两种通知模式 × 两种 wait mask × 十种长度（1/2/4/8/16/32/64/128/256/512）共 80 组。每组预热 10 次、记录 10 次；每次 launch 检查 65536 个输出、16 个 barrier parity 状态及两个 active mask，共 1600 次 launch 全部通过。采样监控未发现外部 GPU 进程。

计时是设备内 clock64 的指令区间；数据复制、校验和主机循环在区间外。区间包含一次性描述符准备、参与 mask 选择、最终等待和退出路径，所以截距不是纯硬件延迟。

第一遍顺序的最小时钟跨度示例：

| QK/PV 对数 | 无中间通知，单 lane | 四次通知/对，单 lane | 无中间通知，整 warp | 四次通知/对，整 warp |
|---:|---:|---:|---:|---:|
|1|999|1739|962|959|
|2|1511|2242|1474|1471|
|128|66023|66754|65986|65983|
|512|262631|263362|262594|262591|

128 和 512 对作为斜率端点，64 和 256 对作为留出点：八组拟合斜率为 511.9661–512.0000 cycles/对，留出残差不超过 13 cycles。整 warp 部分最小值存在 13-cycle 变化，原始十个样本全部保留，不把小差值解读为通知带来的加速。

单 lane 的通知差异约 731 cycles，整 warp 的对应最小跨度差异只有数个 cycles。这证明旧截距不具有所需要的可迁移性；不能进一步声称 731 是某种重试延迟、每个 commit 的成本，或原生 FA 可以节省的周期。理论 Tensor Core 服务参数仍为 512，不新增每 tile 通知延迟。

证据：`mma_wait_width_patch_audit.json`、`mma_wait_width_try0.results.json`、`mma_wait_width_audit.json`。运行前检查、黄金校验和 telemetry 均保留。

## 3. EX2 结果延迟进入依赖图

既有独立 EX2 单依赖链实验在 16/64/256 次循环给出恰好 14 cycles/目标指令的斜率，相邻斜率均为 14，残差为零；native 工作量和结果依赖来自 `ldred32.sass`。

这次仅新增无谓词 `MUFU.EX2` 对结果 scoreboard 等待者的 32 条边，延迟为 14。两个 `@P0 MUFU.EX2` 来源保守省略，避免把可能未执行的操作当作必需工作。原有节点、边及参数不删除。首次检查器把有谓词的两处也计入预期数量，静态断言失败；检查器已按上述保守范围改为 32，没有因此发生失败的 GPU 运行。

| 模型 | 原结果 | 补入 EX2 结果依赖后 |
|---|---:|---:|
| 最大循环均值 |772|772|
| softmax phase 求解器证明的下界 |779|779|
| softmax phase 已找到的可行调度 |832|829|
| 整体条件下界 |786|786|

829 是求解器找到的一个可行调度，不是最小值；与原来的 832 有差异也不代表新增约束让硬件加速。两次都只运行限定时间的优化搜索。用于理论上限的是已证明下界，不能拿可行调度代替它。

最大循环算法的四项测试通过，包含与 100 个小图穷举结果的对照。模型差异检查确认只增加 32 条 EX2 结果边。复核入口为 `check_ex2_result_model.py`、`run_ex2_phase_model.py` 及其 JSON 输出。

## 4. 当前理论上限与下一处缺口

当前仍为每 SM 每 KV tile 8,388,608 FLOP、稠密 FP8 服务需求 512 cycles、条件周期下界 786 cycles。因此最高为同频稠密 FP8 指令峰值的 65.14%；按标称 4.5 PFLOPS 等比例参考为 2.931 PFLOPS。完整口径和实测对比见 `THEORETICAL_CEILING.md`。

本轮排除了两种把理论周期人为增大的做法：把 elected-lane 的流尾截距重复加到每个 FA tile，以及把所有 EX2 的 14-cycle 延迟逐条相加。尚未解决的是多角色共享发射资源、逐 tile barrier phase 重用和两 CTA 返回交接共同形成的闭环。继续工作应围绕这个闭环进行，不重复测已经稳定的 SS/TS 长流容量，也不使用未经验证的调度策略把上限调到接近实测。
