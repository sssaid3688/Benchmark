# TMEM 与本地同步完成边界验证

本次只补充独立指令/同步参数；没有使用 FA 实测 cycles 拟合任何参数。原生 FA 三个消融二进制未修改。

## TMEM：先修正计时边界，再报告结果

源码中的 `tcgen05.wait::ld` 并没有让独立的结束 clock 等待 TMEM 返回。编译器将结果的 scoreboard 等待推迟到了后续使用者；原二进制结束 clock 不带等待位，测到的是提前读取时间戳。

为隔离这一点，保留六个独立微内核全部计算指令，先把开始 clock 移到第一条 LDTM 紧前，再制作 early/wait 两份 cubin。它们只相差六个字节，即每个内核结束 clock 的一个控制字节。每轮全部返回数据与 reduction 结果均写入独立输出并校验。NCU 核对六个实际加载内核的指令位置及动态 load 次数。

| 操作 | early 时间戳跨度 | 完成后跨度 | 条件 load→完成 cycles |
|---|---:|---:|---:|
| 普通 x2 stats | 3 | 12 | 11 |
| 单 LD.RED x32 | 3 | 29 | 28 |
| 单普通 x32 | 3 | 27 | 26 |
| 单普通 x64 | 3 | 43 | 42 |
| 两条 LD.RED x32 | 5 | 47 | 46 |
| 两条普通 x32 | 5 | 43 | 42 |

最后一列减去开始 clock→首 load 的 1-cycle 编码间隔，假设同 SM 两次时间戳偏移抵消。单 warp 每配置 472 个有效样本；除 x2 min=12、median=13 外，其余单 warp 完成跨度 min=median=p90。1/4/8 warp 配置中每 warp 的独立跨度一致或接近。

增加第三份 aggregate 控制：首 LD.RED 不分配 write barrier，仅等待末条 load，与原生 FA 的聚合完成方式一致。只修改对应控制位，所有输出通过；两条 LD.RED 的单 warp 跨度在 1/4/8 warp 配置下仍为 47。

这些是**孤立返回延迟**。不同 warp 开始时间被外围写出和控制代码错开，不能拿 all-warps span 推导 TMEM 带宽。双条减单条的 18/16 cycles 也尚未验证为通用 initiation interval。以前没通过留出配置的多 warp 吞吐模型仍然不采用。

## CTA 本地交接

只移动独立 barrier 微基准 producer 的开始 clock，使其紧贴 arrive；所有其他指令次序、控制字和文件字节核对。NCU 核验实际加载边界。

producer 延迟 128/512/2048 cycles，1/4/8 consumer warp 的整体跨度分别为 44/50/58，min=median=p90；producer 自己的 arrive 前后跨度恒为 2。最乐观单 consumer 参数：

`arrival→ready-branch = 44 − 1(start→arrive) − 5(branch→clock) = 38 cycles`。

这是一个到达 lane、一个等待 warp、本地 CTA 的条件参数，不是跨 CTA、多到达者 quorum 或 ready-check 发射延迟。8192-cycle producer 延迟触发不同重试路径，未混入该标定。

## 对理论模型的影响

新增 `stats_load_result=11, tmem_load_result=28, score_pair_result=46, local_role_handoff=38`，结合已有 SS/TS 通知尾部 134/102，事件图 794 节点、848 边，最大循环均值仍为 704。1024-cycle 的条件周期调度仍可行；此可行性不证明它是最小周期或硬件预测。

新审计 load warp：四 KV 展开有 348 条指令，平均 87/KV。leader SM 总 issue 下界从 631.5 修正为 653.25；模 4 映射下最忙 scheduler 的 786-cycle 条件下界不变。

完整理论最大瓶颈仍未证明。下一步应针对跨 CTA 返回与资源竞争的闭环约束；不能再把独立未竞争参数简单相加来逼近实测。

复核文件：`tmem_boundary_model.json`、`tmem_boundary_patch_audit.json`、`tmem_aggregate_patch_audit.json`、`handoff_boundary_model.json`、`load_wait_path_audit.json`。所有 GPU 校验已完成，本节没有排队或运行中的测试。
