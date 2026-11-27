# TMEM 并发读取与 deferred barrier 的校验记录

2026-11-28。本轮新增独立实验，没有用完整 FA 的实测时间拟合任何参数，也没有修改生产 FA 内核。

## 已验证：原生布局下的 TMEM 读取循环

原生两个 softmax 组使用相同的 TMEM 行分组，列偏移为 0/64。新测试使用同样的 stride=64，同时保留 stride=128 对照。每个参与 warp 每轮读取 64 个 FP32 数，两个返回值进入连续的累加链，循环结束后检查所有 64 个数和完整 checksum。固定地址消除了旧测试中的 SHFL 和地址反馈。

测试共 72 个配置，每配置预热 10 次、测量 10 次，所有 1,440 次运行均检查结果。64/1024 次循环决定斜率，256 次作为留出验证。计时使用同 SM 的 clock64，取最早开始到最晚结束的整体跨度；启动差异为固定项，未把 CPU 循环或 launch 时间计入。

| 指令组合 | 1 warp | 2 warp | 4 warp | 8 warp |
|---|---:|---:|---:|---:|
| 两次 LD.RED x32 | 76 | 76 | 76 | 80 |
| 两次普通 load x32 | 72 | 72 | 72 | 74.999 |
| 一次普通 load x64 | 75 | 75 | 75 | 79 |

单位为该独立循环的 cycles/轮，stride=64。LD.RED 的四个配置及 x64 的四个配置，256 次循环的留出误差均为 0；普通 x32 的 8-warp 留出误差为 -0.8 cycles（整个 256 次循环跨度）。stride=128 的部分 8-warp 配置有非零误差，完整保留在 `tmem_stream_model.json`，没有宣布所有布局满足一条精确公式。

这些数**不是纯 TMEM 指令的服务周期**。循环中仍有 WARPSYNC、R2UR、两条 FADD 和循环控制，LD.RED/x32 两种循环有 11 条指令、33 cycles 编码间隔，x64 有 9 条指令、31 cycles 编码间隔。普通 load 对照只累加最后两个元素，没有软件 max，不能代替已完成的原生 FA LD.RED 消融。

8 warp 一轮提供 65,536 bytes 的 score 数据，80-cycle 斜率对应 **819.2 bytes/SM/cycle 的已实现交付速率**。这是此隔离环境下已实现能力的证据，不是硬件带宽上限，也不是原生 FA 必须消耗 80 cycles 的下界。它没有显示出严重的纯 score-load 拥塞；和 Tensor Core、stats、输出数据同时访问时的竞争仍不在这个实验中。

NCU 仅用于核验实际加载的 SASS：三个配置均为 stride64、8 warp、1024 次循环，每条目标 load 和两条 checksum FADD 都执行 8,192 次。计时区域逐条匹配，循环未被展开、删除或移出。NCU 的插桩时间没有参与斜率。

## 被拒绝：直接在 deferred barrier 后取结束时间

`named_release_probe.cu` 使用 512 线程、总共享内存 179,632 bytes；延迟 leader warp，让其他 warp 提前到达 barrier。每轮检查共享数据交接，并保存每个 warp 的起止 clock。起始 clock 经审计移动到 BAR 紧前，实际加载代码也用 NCU 核对。

`BAR.SYNC.DEFER_BLOCKING` 后的独立 CS2R 可以先执行：最晚到达的 warp 自己的时间跨度仅 2 cycles，而其他 warp 的结束时间早于它到达 barrier 的时间。数据交接检查仍通过，因此这 2 cycles 不是 barrier 释放延迟。

研究文献同样描述 deferred barrier 只在部分后续指令处阻塞，而不会立即停止全部计算。该文研究的具体指令分类不能未经验证就全部推广到这次 B300 二进制。[Wang 等，§II-A、§III-A](https://arxiv.org/html/2611.24437v1#S3)

后续尝试均未作为参数采用：

| 尝试 | 结果 | 处理 |
|---|---|---|
| 只让结束 CS2R 等待 BAR 的既有 read scoreboard | 4-warp 配置仍触发“结束早于最后到达”的校验 | 拒绝，不解释成 release latency |
| 把结束 CS2R 移到后面的 LDC issue 后 | 仍触发同一校验；该变体尚未单独核验运行时控制位 | 拒绝，不推广为 LDC 的通用硬件语义 |
| 移到 LDS 后并添加结果 scoreboard wait | 4-warp 共享数据检查失败（thread96=0） | 变体无效；不从它推导任何延迟或原生内核错误 |
| 加条件分支和 32 次整数加法，检查原生 BRA.U 的 gating | ptxas 把 32 次加法折成一条 VIADD，并生成另一种控制流 | GPU 运行前拒绝；没有把它当成目标指令实验 |

失败日志和二进制均保留。只有 early 变体的实际加载代码经过 NCU 确认；它的 8-warp 配置中，起始 clock、BAR、结束 clock 每条均执行 1,024 次。完整源码计数、时间边界和证据状态见对应 audit 文件。

## 对当前理论模型的修正

原生 FA 的 BAR 后首先是 `BRA.U !UP6`，不是这里的 CS2R。本轮尚未证明这条 BRA.U 是否就是阻塞点，**不能据 CS2R 的行为断言原生 BRA.U 也提前执行**。

为避免依赖未验证的前提，当前模型默认去掉原先四条“两个组到 BAR 后，才允许彼此执行下一条指令”的汇合边。旧行为仅由显式 legacy 开关恢复，用于重现历史结果。

- 事件图从 854 条边放宽到 850 条边，最大循环均值仍为 **767 cycles**，证书仍落在 MMA controller 循环。
- 独立的发射工作量约束仍为 **786 cycles**，条件上限及实测占比不变。
- 旧的 softmax 阶段 776-cycle 下界依赖即时汇合和阶段切分，暂时撤出已接受的界；原始 JSON 留作历史记录。
- 旧的 T=1024 可行调度逐边复核后仍满足放宽的模型。没有重新求解或把可行值说成最优周期。

这次修正提高了模型的保守性，没有把未经证实的同步开销加上去缩小性能差距。完整最大瓶颈和紧理论上限仍未确定。

复核入口：`analyze_tmem_stream.py`、`audit_tmem_stream.py`、`profile_named_release.py`、`check_deferred_relaxation.py`。
