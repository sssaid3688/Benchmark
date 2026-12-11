# 为什么不能直接用 FA4 的 BF16 利用率判断当前 MXFP8 实现

论文报告的是 B200 上 BF16 的最高约 1613 TFLOPS、71% 利用率，并说明其两个 Q/O tile 交替推进的流水，以及软件 exp 分流带来的额外寄存器、指令和延迟成本。论文列出 BF16 MMA 8192 ops/cycle/SM、B200 exp 16 ops/cycle/SM、B300 exp 32 ops/cycle/SM，并明确简化的吞吐模型没有覆盖全部资源。[FA4 §2.2、§3.1](https://arxiv.org/html/2603.05451v1)

以下来自本项目源码、已核验机器码和实验，不是把论文的性能结果移植为本项目结论。

## 精度口径和流水不同

当前 MXFP8 的 QK/PV 矩阵乘目标吞吐是 16384 ops/cycle/SM；历史独立全卡 QK/PV probe 已验证每对 512 cycles 的持续服务能力。相同 M=N=D=128 的两次 MMA，数学工作量为 4MND=8,388,608 ops；BF16 对应 1024 cycles，MXFP8 对应 512 cycles。

但 score、max、sum、exp 仍为 FP32 路径，元素数量没有减半；TMEM 的 score/output 处理、同步和控制流也不会因输入从 BF16 改成 MXFP8 自动减半。MXFP8 还要处理 scale factors 和 FP8 P pack。因此，矩阵乘峰值更高会提高隐藏这些工作的难度。

仅作为分母口径的示例：1.6 PFLOPS / 2.25 PFLOPS ≈ 71%；如果只把分母改为 4.5 PFLOPS，则为约 36%。这不是对任何 FP8 实现的性能预测，更不能在不同 shape、时钟、精度和算法之间直接比较这两个百分数。

本代码每 CTA 处理一个 128 行 Q tile，两个 softmax 组分别处理同一批行的左右 64 列。它们是 N 方向分工；没有变成两个独立 Q/O tile 的 ping-pong。O 复用和 P 发布的依赖结构也须从本代码核验，不能由“使用两个 softmax 组”推断已经采用论文的流水。

## B300 的 exp 翻倍为什么不等于整核翻倍

每个 tile 的纯硬件 exp 理想工作量为 128×128/32=512 cycles/SM，与 MXFP8 两次 MMA 的 512 cycles 同量级。当前 12/64 软件分流把硬件 exp 工作量降至约 416 cycles，同时增加多项式、重建及寄存器操作。理想资源工作量可以重叠，不能直接相加为真实 kernel 周期。

本轮全硬件 exp 对照在 S170100 提升 6.57%，S510300 提升 2.29%，且三个非对齐 shape 精度通过。这证明当前分流比例在这些 B300 配置下有改进空间；它不等于“exp 在原版中独占这几%的时间”。row_sum 固定 O 策略后还有约 6% 收益，也说明非 exp 工作不能忽略。

原生 S170100 的普通硬件计数确认，2-CTA 补齐后实际执行 237,239,229,480,960 个 dense FP8 math ops，和 1330 个 Q tile × 1329 个 K tile 完全匹配；TC active 为 39.88%，issue-active 约 0.50，eligible warps 约 0.86。该报告使用基础频率和 5 次硬件重放，时间只用于诊断，不替代 NSYS clean 性能。

这些数据表明当前矩阵乘单元没有持续吃满，但还不能仅凭单个 aggregate counter 把剩余时间全归给某个资源。最终需要把 native、全硬件 exp、常量 P 流水在同一 O 策略下的实际工作量和性能连接起来。

该报告还可做全卡工作量归一化：21280×1329/148=191088.65 个 CTA/KV step 每 SM，245344095.35 个平均 SM elapsed cycles 除以它，得到约 1283.93 cycles/step；数学理想值为 512 cycles/step，容量比 39.8776%，与报告 TC active 39.88% 相符。这里的 1283.93 是全网格平均归一化值，不是打点量到某个 CTA 的单步间隔；不能把约 772 cycle 的差额全部称为 softmax 或等待。报告对应 NCU 基础时钟，按周期/时间反算约 1083.29 MHz，不能把它与未锁频 NSYS 时延混用。完整计算及原 CSV SHA 在 `native_compute_normalization.json`。
