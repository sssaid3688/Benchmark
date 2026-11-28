# TMA 操作数读取与 K/V 槽反馈复核

本轮新增了两个独立结果：TMA 读取边界的条件最小等待，以及原生 K/V 环形缓冲的因果依赖。它们没有改变当前整体 **786 cycles/KV** 的条件下界，也没有证明完整 FA 已接近理论上限。全过程没有使用完整 FA 的时延来拟合参数；生产 FA 与之前的 LD.RED 消融结果未改。

## 1. 独立 TMA 读取实验

使用 B300、CUDA 13.0.88、`sm_103a`。每个 cluster 两个 CTA，每 CTA 512 线程、总 shared memory 179632 B；warp 13 的 elected lane 发出 4D TMA。三个 kernel 分别搬运普通 256 B、普通 8192 B、256 B multicast。multicast 的两个源写入每个目标 CTA 中互不重叠的区域，目标 mask 为 3。

每轮先设置 leader 的事务屏障，再让两个 CTA 发出请求。普通传输期望计数是 `2*BYTES`；multicast 是 `4*BYTES`。计时结束后，另行等待搬运完成，再逐字节比对输入、检查屏障相位，之后才复用 shared memory。这个完成等待位于计时区间之外，因此本实验不能给出数据搬运完成的延迟。

对同一个编译产物做共同的计时边界调整：把起始 clock 移到 TMA 前，保留或增加所有原有操作数准备间隔。early/wait 两个版本只相差结束 clock 上的一个 read-scoreboard wait bit；每个 kernel 一位，总计三个字节。TMA 自身的 read tag 已由编译器设置。静态检查确认全部其他机器指令、控制字和顺序相同，没有 PTX 回退。每个实际运行副本的哈希均与审计二进制一致。

再把起始 clock 的编码间隔从 1 改为 3、7 cycles，作为计时边界留出验证。每种间隔的 early/wait 仍只相差上述 wait bit；后续测试颠倒 early/wait 顺序，kernel 配置内部也前后倒序。

| 起始间隔 | early 最小跨度 | 普通 TMA wait 最小跨度 | multicast wait 最小跨度 |
| --- | ---: | ---: | ---: |
| 1 | 3 | 14 | 15 |
| 3 | 5 | 16 | 17 |
| 7 | 9 | 20 | 21 |

减去明确保留的起始间隔后，得到普通 TMA **13 cycles**、multicast **14 cycles** 的条件读取边界。普通 256/8192 B 的结果一致。early 的全部样本均等于表中值；wait 有部分高 1–2 cycles 的样本，完整分布保留在 JSON 中，不能把最小值称作所有请求的固定延迟。

正式测试共 72 组结果、84960 个计时样本、720 次 kernel launch；每组 10 次预热、10 次采样。另有原始及修改后二进制的 9 次 smoke launch。所有 launch，包括预热，均检查所有轮次的数据与相位。没有其他 GPU 任务干扰，没有使用 NCU 软件插桩。

限制：这是隔离请求、unswizzled UINT8 box 下的读取边界；不是 TMA 吞吐率、不是数据就绪时间，也不包含原生 FA 的 outstanding-request 竞争。native FA 的描述符布局不同，迁移到 FA 的 13/14 参数明确带有条件。审计的是二进制及运行副本，不宣称读取了 GPU 内存中的 SASS 或取得动态指令计数。

## 2. 原生 loader 与槽复用

源代码、编译宏和对应 SASS 已归档于 `loader_slot_source_audit.json`。`MXFP8_KV_STAGES=12` 表示 K/V 共用 12 个槽，即六对；原生 loader 以四个 KV tile 为一个展开循环。

一个容易错位的依赖是：controller 的第 k 轮先等待 K(k)，之后等待 **V(k)**，再执行 **PV(k−1)**。因此 V(k) 的搬运就绪边必须接到本轮 `0x2e20` 等待返回，不能接到下一轮。

PV(k−1) 后依次提交 O，再释放 V(k−1)、K(k)。相应的槽下一次用于 V(k+5)、K(k+6)。模型同时要求释放指令已经发出、先前 PV 的 backend service 已结束，才允许下一次 producer acquire 返回。未知的 completion/notification 尾部延迟仍按零放松，没有把 O 的复合等待延迟重复加到槽释放上。

将 loader 的四 KV 展开与六对缓冲合并为 **12 KV 超循环**，得到 10572 个节点、11889 条边；跨超循环的边只带一轮延迟，避免把跨两轮的依赖误当一轮。检查覆盖了 V 的提前等待、K/V 槽身份、跨超循环回绕，并验证展开前后的独立 loader/controller 周期不变。

| 约束 | cycles/KV |
| --- | ---: |
| loader：ready check + 普通 LDL.64 | 258.25 |
| loader：再加入 TMA 读取 13/14 | 270.50 |
| 加入六对槽复用后的流水 recurrence，未知尾部为零 | 772.00 |
| 已有条件指令发射约束 | 786.00 |

其中 270.5 来自完整四 KV loader 循环的 1082 cycles。取约束的最大值后仍为 786，不能把 270.5 和 772 相加。

## 3. 未知搬运延迟的敏感性，不是测量结果

下面把每条 TMA 发出至 consumer wait 返回的约束统一设成假设值 D，保持其他条件不变，仅用于说明模型对这个未知量的响应。**这些 D 不是硬件参数，不是从 FA 时延反算的。**

| 假设 D | recurrence cycles/KV |
| ---: | ---: |
| 0 / 128 / 256 / 512 / 1024 / 2048 | 772.00 |
| 4096 | 946.45 |
| 8192 | 1765.65 |

在这一放松模型中，第一个使 recurrence 超过 772 的整数 D 为 3197；第一个超过整体 786 的整数 D 为 3293。它们只是该模型的敏感性阈值，不能据此断言实际 TMA 延迟、排除 loader 瓶颈，或认定单一硬件是完整 FA 的最大瓶颈。请求吞吐、排队、缓存、跨 CTA 通知以及 warp 调度的耦合还没有全部确定。

## 4. 对总模型的影响与复现

当前下界仍为 786 cycles/KV。Tensor Core 纯服务需求为 512 cycles/KV，所以同频 dense FP8 峰值比例的条件上限仍是 `512/786 = 65.14%`。按名义 4.5 PFLOPS 归一化约为 2.931 PFLOPS；之前长 shape 的实测 1.717–1.749 PFLOPS 对应这一名义上限的约 58.6%–59.7%。主测试频率会变化，该比例不冒充严格同频利用率。完整瓶颈及上界紧致性仍未证实。

主要文件：

- `tma_read_probe.cu`、`tma_read_build_command.json`：源代码与编译命令。
- `prepare_tma_read_boundary.py`、`prepare_tma_read_gaps.py`：原生边界、单变量修改与静态审计。
- `run_tma_read_boundary.py`、`run_tma_read_gaps.py`：独占窗口监控与逐 launch 校验。
- `analyze_tma_read.py`、`tma_read_result_model.json`：条件读取参数与全部分布。
- `loader_cycle_bound.py/json`：loader 内部依赖。
- `loader_slot_feedback.py/json`、`check_loader_slot_feedback.py`：槽反馈、最大循环均值证书及检查。
- `ceiling_comparison.py/json`：先构造理论，再读取实测数据作比较。

原始归档 `tma_read_raw.tar.gz` 共 53 个文件、2425483 B，SHA256 `d6c2d97c2dca19bd6d15f45d46fa54b053860e160975273d0bfcefeecf2728e1`。已在本地逐文件校验。原始二进制/SASS 保留在归档内；仓库中的文本如经尾空格规范化，应以归档中的原始字节核对实验哈希。
