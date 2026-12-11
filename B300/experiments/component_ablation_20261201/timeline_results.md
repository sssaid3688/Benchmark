# B300 FA 流水时间线：局部重叠成立，探针不适合量化 native 成本

本轮时间线保持了输出精度和摘要，但使主 kernel 时延增加约 **10%–15%**。因此它适合展示这个 cluster 的依赖、预取和反压位置，不能把图中各段相加当成原生 FA 的组件耗时，也不能据此确定 HBM、softmax 或 correction 是唯一瓶颈。

依据为 `timeline_runs.json`、`timeline_summary.json`、`timeline_build_manifest.json` 和 `pipeline_timeline.png`。下面的阶段时间均来自**插桩版本**；native 性能采用独立 NSYS 主 kernel 时长。

## 输出正确性与扰动

宏关闭的重编译版本，所有 device function 机器字与既有 native 基线一致。B=1、H=16、D=128，S=129/8193 的两臂均通过 O/LSE golden，摘要完全相同。S=8193/170100 的 ABBA 性能运行也全部保持两臂及重复运行的 O/LSE 摘要一致；S=170100 没有在本轮跑完整 golden。

每次性能进程预热 10 次，随后采 10 个主 kernel GPU 时长；ABBA 每臂共 20 个正式样本。未运行 NCU，未启用 SourceCounters。主 kernel 的 512 threads、128 个静态寄存器及 179,632 B dynamic SMEM 不变，但这不意味着指令调度、warp 可发射性或角色内部寄存器活跃范围没有变化。

| S | 关闭探针最优 ms | 开启探针最优 ms | 最优时延增加 | 中位数时延增加 |
|---:|---:|---:|---:|---:|
| 8193 | 0.415490 | 0.476259 | 14.63% | 14.62% |
| 170100 | 135.919994 | 149.557403 | 10.03% | 10.60% |

只采一个 cluster 并不能消除全 kernel 扰动：源码插桩和选择分支会参与整段编译，改变活跃寄存器和调度；被选中的线程还会读时钟、写全局内存。当前扰动大小足以否定“这是 native 各阶段精确成本”的解释。

## 采样范围与图的读法

采样 CTA x=0/1、y=z=0，KV tile 8..23，每个 softmax 组和 correction 组仅取第一个 warp 的 lane 0，loader/MMA controller 各取一个 lane。实际采到的两个 SMID 是 142 和 143；图中的 SM0/SM1 指逻辑 peer 0/1，不是硬件编号 0/1。QK/PV controller 只在 leader 上记录，peer 缺少相应记录是预期行为。

![S170100，一个 cluster 的 tile 8..23 插桩时间线](/C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/pipeline_timeline.png)

图取 `timeline_perf_q170100_abba1_probe_w1` 的最后一次 kernel 启动。每次进程的数组保留最后一次启动的时间戳；它不是 10 个正式样本的平均时间线。条件 rescale 记录根据最后一次启动的 flag 过滤，避免把 warmup 的旧记录带入。

5 份有完整窗口的 trace（1 份 S8193 golden、4 份性能 trace）都呈现 **32 ns 的观测量化网格**。这是实际时间戳差值的 GCD，并非对硬件时钟绝对分辨率的完整校准。0 ns 只能表示两个观察点没有被这次采样分辨开；32 ns 的区间也不能解释成精确的单指令延迟。偶数个样本的中位数可能落在 16 ns 的半格上，这只是统计运算。

蓝色是提交线程的程序区间，不是 tensor core 的执行区间；灰色是观察到的等待与调度时间。S-load 后的边界已经包含原有 load fence 和两组共 256 threads 的 named barrier。图的绿色跨度包含 score 路径、计算、转换、P store 与释放等工作，不能称为 exp 单独耗时。

## 当前可以直接观察到什么

下表是两份性能 trace 各自 16 个 tile 的中位数范围，单位 ns。它只描述这个窗口、这个采样 warp 的插桩行为。

| 观察点 | S8193 | S170100 |
|---|---:|---:|
| Leader 相邻 QK 提交开始的间隔 | 960 | 960–992 |
| Leader K ready wait | 96 | 96 |
| Leader V ready wait | 32 | 32 |
| PV 的 O slot acquire | 192–224 | 224 |
| PV 的 P slot acquire | 32 | 32 |
| Loader K empty-slot acquire，两个 peer | 96 | 96 |
| Loader V empty-slot acquire，两个 peer | 640–688 | 672–688 |
| Peer0 G0：score-load 会合返回到 P release | 512–544 | 544 |
| Peer1 G0：score-load 会合返回到 P release | 448 | 448 |

**Loader 明显在前面预取，但会被可复用 slot 反压。** 同一 K tile 的 TMA 提交结束，比该 tile 的 QK 提交开始早约 4.53–4.54 μs（S8193）和 4.66–4.67 μs（S170100）。结合约 0.96–0.99 μs 的 QK 节拍，可以说它提前约 4–5 个 tile 的时间；按离散编号核对，在未被窗口右边界截断的 QK(k) 开始点，最后已提交的 K 是 k+4，loader 随后准备 k+5。不能将“约 5 个 tile 时间”误写成“已完成 5 个未来 tile 的 HBM 读取”。

Loader 灰色长段主要落在 **producer empty-slot acquire**，不是读 HBM 的完成等待。它表示旧 K/V slot 尚未被下游释放，loader 不能继续覆盖。K/V 共享 12-stage 环形资源，每个 KV tile 使用两个 stage；这种领先幅度与有界预取窗口相容。这里能证明有限缓冲和下游消费在约束 loader 推进，不能证明全卡 HBM 已有富余或完全不是瓶颈。

**不同角色存在重叠，流水没有把所有阶段串成一条线。** 图中 loader 提前推进，G0/G1 及两侧 CTA 同时处理分数，correction 和下一批 softmax 也有时间交叠。例如所示 trace 的 peer0 G0 在 15 个可比较相邻 tile 中，有 7 次其当前 tile 的 S-wait 返回→P-release 区间与下一 tile 的 QK 提交区间相交。它证明程序区间重叠；没有精确 MMA start/end 事件，不能据此算 tensor core 利用率或计算/搬运重叠百分比。

**PV 在 O slot 上观察到的等待大于随后 P slot 上的等待。** 这提示 O 的复用链值得优先检查，但 acquire 顺序是先 O、后 P：等待 O 时，softmax 已经有时间继续生成 P，所以后测的 P wait 可能被前一段等待隐藏。不能由 32 ns 的 P wait 推出“softmax 免费/不限制吞吐”。

correction(t) 消费 softmax(t) 的 max stats，修正的是 PV(t−1) 留下的 O，释放后放行 PV(t)。因此 O acquire 较长可以包含前一轮 PV 完成、stats 就绪、correction 调度、rescale、release 到达等多种贡献；它不等于 correction 算术的独立延迟。

窗口中两个采样 correction warp 共 32 个 tile/warp 事件，27 次进入 rescale（84.375%，分别为 14/16 与 13/16）。这只是 **tile 8..23 的早期窗口**，不能推广为整个 S170100 kernel 的 rescale 比例，也不能代替已开展的固定 skip/execute 因果对照。被采样的 conditional rescale 程序区间中位数约为 peer0 256 ns、peer1 224 ns；仍不能把它直接乘全局 tile 数算 native 总成本。

## 还不能据此回答的问题

| 想证明的判断 | 还需要的独立证据 |
|---|---|
| HBM 或 L2 带宽限制全卡吞吐 | 未插桩 native 的实际字节数/吞吐、TMA 活动及不同流量/预取深度的受控变化 |
| SMEM/TMEM 服务限制 MMA 或 softmax | native 下各类实际搬运计数与资源压力，区分 TMA 写 SMEM、MMA 读 SMEM、TMEM score/P/O 读写 |
| correction 是主要串行瓶颈 | 固定 skip/execute、保留握手的算术/搬运消融，加上 native 动态执行证据；不能只看 O wait 大 |
| softmax 算术限制 tensor core | 精度保持或 matched-output 对照、native tensor 活跃/发射情况，与 P/O readiness 一起分析 |
| 某一 warp 代表组内最慢者 | 更稀疏的多 warp/不同 CTA 窗口，且重新量化探针扰动 |

普通计数器和对照实验应独立于这个 globaltimer 探针运行，继续避免历史上失败的 globaltimer + SourceCounters 组合。当前 exp 前后 timer 的实际 SASS 顺序没有完成逐条核对，**不使用该区间单独计算 exp 耗时**；memory clobber 并不能给所有寄存器浮点操作建立硬件依赖边界。

这轮可用于讲解的结论是：一个 cluster 的 loader 提前预取、空 slot 反压、softmax 双组处理以及 O 复用依赖都在观测中可见；实际存在角色间重叠。native 的定量成本和全卡瓶颈归因仍应由低扰动计数器与严格匹配的消融完成。
