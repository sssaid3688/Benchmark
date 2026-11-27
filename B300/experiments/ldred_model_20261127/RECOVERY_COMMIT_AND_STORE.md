# GPU 恢复、UTCBAR 校准与写回取时反例

更新：2026-11-28。GPU 已恢复，**无需重启机器**；此前的重启请求已撤回。完整 FA 的紧理论上限仍未得到，本轮没有调整 786-cycle 条件界。

## GPU 状态恢复

先前 Xid 13/43 之后，GPU 无计算进程却持续显示 100%，设备重置被拒绝。本轮先确认该状态仍在，再运行独立的 256 字节显存健康检查：创建本进程 CUDA context、分配、清零、回读、释放显存，并用 `cudaDeviceReset` 释放本进程 runtime context。全部调用成功。

随后连续六次读取（间隔 2 秒）均为 0% 利用率、0 MiB、120 MHz，功耗约 127 W。之后的独立 MMA 与 TMEM 实验也完成数据校验。可以确认设备已恢复；不能据此单独确定哪个调用消除了异常状态。

没有重启机器，也没有重载驱动。DCGM 和 persistence 服务保持 active。触发异常的 globaltimer NCU SourceCounters 配置仍处于 quarantine，**恢复设备不意味着该失败实验可以自动重跑**。历史故障记录与原始报告均保留。

## UTCBAR 读屏障：可接受的新增约束

`mma_commit_read_probe.cu` 在 2 CTA、每 CTA 512 线程、总 shared 179632 B 下，分别提交 SS / TS 的 1、2、4、8 条 K32 MMA，之后测量 UTCBAR 的读屏障释放。每次启动逐元素检查全部 32768 个 accumulator，检查 1024 个线程的 arrival 次数；每配置预热 10 次、采样 10 次，保留 1180 个轮次。

early/wait 两个执行文件在 8 个 kernel 上合计只相差 8 个 bit：wait 版本给结束 clock 增加对应 UTCBAR read-scoreboard 等待。起始 clock 统一移到 UTCBAR 紧前，其他指令顺序、地址、跳转和受保护元数据已审计。

| 类型 | MMA 条数 | early 时钟跨度 | wait 时钟跨度 |
|---|---|---:|---:|
| SS | 1 / 2 / 4 / 8 | 均为 3 cycles | 均为 13 cycles |
| TS | 1 / 2 / 4 / 8 | 均为 3 cycles | 均为 13 cycles |

每个配置的 min、median、p90、max 完全相同。扣除起始 clock 到 UTCBAR 的 1-cycle 编码间隔，得到**有前提的读屏障释放参数 12 cycles**。它不随 MMA 命令数增长，因此没有依据把整批 MMA 的数百 cycles 完成时间加在这条读依赖上。

为避免重用出错的 profiling 方法，本次没有运行 NCU。运行文件的 SHA256 与补丁产物相同；cuobjdump 确认无 PTX fallback，两个 ELF 中只有一个含这 8 个 kernel。结合 early/wait 的可重复差异和完整输出检查，验证目标操作保留在实际执行文件中；这里**不声称做过动态指令计数或设备内存中的 SASS 导出**。

模型新增三条读依赖：`mma:2df0→2e20`、`mma:2df0→2f90`、上一轮 `mma:34f0→2880`，均为 12 cycles。逐边对照确认只有这三条边增加。最大循环均值仍为 772（含前向分支迁移假设），原因是已有其他依赖覆盖了它们。四个数学测试及既有 named-branch 检查通过。见 `commit_read_model_check.json`、`pipeline_cycle_commit_read.json`。

## TMEM 写回：撤销 19-cycle 候选解释

第一版 `tmem_store_boundary.cu` 对每线程回读值求和。x16/x64 的结束 clock 与 STTM 输入寄存器重合，因此原生结束 clock 已携带 store 的读屏障等待。给它增加 fence 等待后，孤立 x16 的跨度由 17 变成 20，x64 由 41 变成 44。最初的 19-cycle 候选来自 x16 的 20 减去起始间隔 1。

随后加强为**每轮、每个元素**核对，而不只比汇总值。编译器因此保留了输入寄存器供检查使用，结束 clock 改用其他寄存器，STTM 不再需要原来的 read tag。所有数据检查仍通过，但 early/wait 的跨度都变成 3 cycles，包括 x64。因此旧数字不能直接解释为通用的 store 完成延迟。

进一步做了两组控制：

- 给 STTM 显式配置 read tag，在开始 clock 前排除该 tag 的历史占用，在计时后的首次回读等待它；两臂仅在结束 clock 的 fence wait bit 上不同。
- 将 fence tag 从 0 映射到原生 FA 使用的 2，重定向其第一次后继等待，保持数据指令不变；两臂仍仅有结束 clock 的一个控制位差异。

这两组共 72 个配置，以及加强校验后的原始 36 个配置，全部逐元素检查通过；所有 clock 跨度仍为 3。各配置每 warp 保留 1180 样本，覆盖 1/4/8 warp、x2/x16/x64、相邻或相隔 128 列的存储布局。执行文件无 PTX fallback，只有一个包含 3 个目标 kernel 的模块，哈希与补丁审计一致。

结论是：**这组独立 clock 不能稳定代表 store 完成时刻，19/43 cycles 均不采用，也不能把 3 cycles 当作 store 完成时间。** 原生代码的 `FENCE.VIEW.ASYNC.T→SYNCS.ARRIVE` 属于内存/同步消费路径，不能由独立 clock 的行为直接替代。PTX 规定 `tcgen05.wait::st` 等待先前异步 store 完成，但未为这种修改后的原生取时序列提供精确 cycle 保证。[NVIDIA PTX 9.0 §9.7.16.8.5](https://docs.nvidia.com/cuda/archive/13.0.0/parallel-thread-execution/index.html)

下一步应以原生的 `STTM→wait::st→mbarrier.arrive→consumer wait` 作为被测链，验证 consumer 实际取得每轮写入值，并将终点放在依赖该同步的路径上。可以先测同 SM 的局部贡献，避免跨 SM clock 相减；不再重复无依赖的 clock-only 变体。只有经过验证的链边界才能进入理论图。

## 留档

`recovery_commit_store_raw_snapshot.tar.gz` 含 63 个原始文件，包含健康检查、UTCBAR 结果、所有写回对照和被替代的汇总校验原型。原始包 SHA256 为 `a9423b53f2b81aef2a67466f47c2f923351596ec0fe2a481c1e3afd7fbe22b2d`，本地逐项核验通过。`store_boundary_clock_audit.json` 明确标记“数据检查通过、完成延迟推断拒绝”，避免后续把这些取时数据误用为模型参数。
