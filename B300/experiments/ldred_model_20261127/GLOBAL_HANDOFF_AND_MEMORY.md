# 单向交接、内存流量与调度探索的证据边界

更新：2026-11-28。完整 FA 的紧理论上限仍未证明，当前接受的条件 issue 下界仍为 786 cycles。本文新增结果没有改变该数字。

**后续状态更新：GPU 已经恢复，无需重启。** 本文下述等待恢复和 UTCBAR 尚未运行的段落是当时的记录；最新健康检查、已完成的 UTCBAR 数据和写回反例见 `RECOVERY_COMMIT_AND_STORE.md`。触发异常的 NCU 配置仍保持禁用。

## 单向交接：数据正确，但时间分辨率不足

`global_handoff_probe.cu` 使用两个 CTA、每 CTA 512 线程、总 shared 179632 B。运行时选择 1/4/8 个 producer warp，以及本 CTA、对侧 CTA、两侧一起到达三种情况。producer 先写 shared payload，再通过与 FA 相同形式的 cluster arrival 通知 rank 0 的 consumer；consumer 检查全部参与者的数据与计数。每轮结束前 cluster 同步，避免跨轮覆盖。producer 的 globaltimer 经静态原生指令审计移至 arrival 紧前。

27 个配置全部完成数据校验，每配置预热 10 次、采样 10 次，128 轮中保留后 118 轮，共 1180 样本。记录的时间差均为 32 ns 的倍数，所有配置中位数为 32 ns，大部分最小值为 0 ns；同内核、同 SM 的长 clock/globaltimer 标定约为 2.02 cycles/ns。

**不能据此把单向交接定为 0 或 65 cycles。** 零值反映粗粒度读数；取均值还需要额外验证量化相位分布。跨 SM 的 clock64 未直接相减，也没有把往返测量除以二。PTX 规定 globaltimer 为纳秒单位的全局计时寄存器，但其行为依目标而定，不能把单位等同于有效精度。[NVIDIA PTX 9.0](https://docs.nvidia.com/cuda/archive/13.0.0/parallel-thread-execution/index.html#special-registers-globaltimer-globaltimer-lo-globaltimer-hi)

## NCU 验证失败及恢复状态

随后仅对第一个配置做 NCU SourceCounters 实际加载验证时，目标 PID 2082384 发生 Xid 13（Misaligned Address）和 Xid 43，应用返回 9。该报告及导出的 source CSV **全部标为无效**，没有用于参数、执行次数或理论模型。失败与 profiling 同时发生，确切原因尚未建立，不能断言是 NCU 缺陷或二进制补丁缺陷。

目标进程退出后，GPU 持续显示 100% 利用率、0 MiB，compute-app 列表为空。重置尝试均返回设备仍被占用。进一步暂时停止 DCGM 和 persistence，确认两者 MainPID=0、fuser 无设备客户端后，重置仍被拒绝；这两个服务已在 finally 路径恢复为 active。没有终止无关计算任务，没有重启机器。重启需要用户授权，因为会影响整台机器的其他服务。

`profile_global_handoff.py` 已加 quarantine 检查，防止自动重试这次失败配置。原始源文件、二进制、报告、恢复日志收录于 `handoff_followup_raw_snapshot.tar.gz`，38 个文件逐一 SHA256 核验；这个原始包保留加 quarantine 之前的复现材料。

`mma_commit_read_probe.cu` 的 early/wait 单位控制实验已构建并静态检查：8 个 kernel 只在结束 clock 上增加对应 UTCBAR read-scoreboard 等待位，early/wait 共相差 8 个 bit。它们在本次 GPU 异常后**尚未运行**，不能给出 UTCBAR 读屏障的 latency。等候空闲的监控进程已退出。

## 内存流量：由实际模板常量计算

`memory_layout_dump.cu` 使用 native A 相同的编译宏和主循环类型，仅输出 host 类型常量，不初始化 CUDA、不启动 GPU。结果如下，单位为每 CTA 的 TMA destination bytes：

| 内容 | 字节 |
|---|---:|
| Q / SFQ（每 Q tile） | 16384 / 512 |
| K / SFK（每 KV tile） | 8192 / 512 |
| V / SFV（每 KV tile） | 8192 / 512 |
| K＋V＋两份 scale | **17408** |

KV stages=12，Q stages=2，TensorStorage=179200 B；其他 pipeline 存储使完整 FA shared 为 179632 B。两 SM cluster 的工作量及流量都翻倍，折算每 SM 的运算强度为 8388608/17408=481.882 FLOP/B。

取全部 destination bytes 均从 HBM 读取这一场景，带宽资源需求为：

```
T_memory = 17408 × 148 × f_SM / BW_HBM
```

2032 MHz 下，8 TB/s 对应 654.402 cycles；7.7 TB/s 敏感性场景为 679.898 cycles，都低于 786。8 TB/s 是官方“up to”的规格参考，不是本板持续带宽的实测保证。[NVIDIA HGX 规格表](https://docs.nvidia.com/enterprise-reference-architectures/hgx-ai-factory/latest/components.html)

**这些是流量场景，不能作为真实 HBM 必需流量的严格下界。** 缓存复用、multicast 会减少片外流量；Q/O 摊销、spill、事务效率和边界成本未纳入。现有 NCU 诊断显示 L2 hit 99.49%、DRAM throughput 0.12%，支持继续检查片上等待；不能排除 TMA、shared、L2 延迟等瓶颈。公式先计算，随后才读取 NCU 观察值，没有用 FA 时长拟合 cycles。

## 调度模拟仍是未验证假设

`instruction_dispatch_model.py` 在已声明依赖和资源约束下试验 round-robin / yield-aware 策略，逐边验证所有生成时刻。FA 探索结果约 920–1002 cycles，**不是理论下界，也不是可用于算力上限的数值**。真实调度策略、启动相位和其他 SMSP 的耦合尚未验证。

后续审计提示：这里历史 `yield_aware` 仅是基于原始控制位的启发式，不能按字面当作已验证的 yield 语义。它在 raw0 时保留当前 warp，并未实现无其他就绪 warp 时的排除周期。已有独立单 warp 数据已排除“raw1 强制排除下一周期”的假设；显式极性候选与待运行的 NOP 单变量验证见 `FP8_SOURCE_SWAP_AND_YIELD.md`。旧结果保留用于复现，不参与正式理论上限。

独立 67 指令算术循环的模拟扩展至 4096 轮：2 warp 随初始相位给出 134–142 cycles，4 warp 为 268 或 274。四 warp 的短窗口里曾出现单 warp 平均小于 268，是其他 warp 落后带来的有限窗口现象；覆盖所有 warp 工作的时间包络始终满足 268 的发射容量界。延长观察窗口后，各 warp 收敛到 268。该检查修正了解释边界，没有证明哪种仲裁策略与 B300 一致，因此没有挑选接近 FA 实测的策略加入模型。

复核入口：`memory_resource_audit.py/json`、`dispatch_convergence_check.py/json`、`global_handoff_profile_*recovery.json`、`global_handoff_profile_reset_clients.json`、`global_handoff_profile_quarantine.json`。优先要求的 LD.RED 消融结果不受本轮失败影响，见 `ABLATION_RESULTS.md`。
