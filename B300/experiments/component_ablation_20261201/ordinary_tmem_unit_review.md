# TMEM 普通计数器单位：单样本逻辑流量校准

2026-12-01，仅 CPU 读取本地已有 CSV、metric catalog、原 native SASS 和源码；没有 GPU、NCU 查询或网络访问。结论：**本 kernel 的读写差给出精确的 256 换算因子，且 stats / final O / correction 流量完全闭合；这仍是单样本模型校准，不是官方单位定义或已测真实带宽。**

## 原始指标定义不改写

`ldred_model_20261127/fp8_conversion_counter_metric_catalog.csv` 保存的定义为：

| 完整指标 | 类型 | 原单位 | 保存的描述 |
|---|---|---|---|
| `sm__mem_tensor_reads_op_ldt.sum` | Counter | byte | `# of tensor memory reads: LDT/LDTM` |
| `sm__mem_tensor_writes_op_stt.sum` | Counter | byte | `# of tensor memory writes: STT/STTM` |

目录中没有“一个计数等于 256 B”的说明，因此保留 `byte` 原标注，不擅自将它改为 transaction / sector / warp 单位。相邻条目明确区分 `...reads_op_utcmma_matrix_a_sp_sf`、`...reads_op_utcmma_matrix_c`、`...writes_op_utccp`、`...writes_op_utcmma`，本次 LDT/STT 指标不覆盖 MMA/UTCCP 的全部 TMEM 访问。

当前 `ordinary_compute_h16_q170100_native.csv` 原始值为：读 `8,074,328,704`，写 `2,638,991,104`，两者单位栏均为 `byte`。报告已通过独立身份审计，见 `ordinary_continuation_origin_audit.json`；这里不将它们直接解释为全线程逻辑 payload 字节数。

## 逻辑流量模型和尾块

shape 为 B=1、H=16、Q=K=170100、D=128。CSV grid=(1330,16,1)，cluster=(2,1,1)，因此实际 CTA 数 C=21280。Q 按合作 cluster 的 256 行补齐为 170240，K 按 128 列补齐为 170112，KV step 数 N=1329。

源码 `sm100_fmha_fwd_kernel_mxfp8_pvmx.hpp` 的 softmax/correction 都只跳过合作 cluster leader 已越界的 tile；最后一个 cluster 即使 peer CTA 的行全部越界，两个 CTA 仍需完成握手。因此不能把 C 减成 `ceil(Q/128)*H`。ResidualMask 在完整 score 读取后处理残余元素；最后 K tile 仍读取完整 128 列。最终 O 的 TMEM 读取也覆盖完整 tile，越界全局输出另行受谓词限制。

原 regular ResidualMask SASS 中，softmax steady/masked 各两次 `LDTM.STAT.x32`、一次 P `STTM.x16`；correction loop 的条件 body 是八次 O `LDTM.x16` 和八次 `STTM.x16`，以 warp vote 共同进入或跳过；final epilogue 另有八次 O `LDTM.x16`。全部 LDT/STT 静态站点可归入这些路径及 stats：stats loop `0x7cf0 LDTM.x2`、final `0x83f0 LDTM.x2`；每步 G0 stats 写一次，final 另写一次。没有把 MMA 的 TMEM 访问混入该模型。

设 U 为未知的 O correction 逻辑读取字节数；同一 rescale body 写回完全相同的字节数 U。

| 项目 | 读取逻辑 B | 写入逻辑 B |
|---|---:|---:|
| score S，C×N×128×128×4 | 1,853,431,480,320 | 0 |
| packed FP8 P，C×N×128×128 | 0 | 463,357,870,080 |
| stats，每 CTA 128 行×2 FP32 | C×N×1024 = 28,959,866,880 | C×(N+1)×1024 = 28,981,657,600 |
| final O，C×128×128×4 | 1,394,606,080 | 0 |
| 条件 O correction | U | U |

stats 读数为 N，而非 N+1：correction 先消费一次初始 C signal 但不读取 stats，然后读 N−1 次循环 stats，最后读一次 final stats。stats 写数则为 N 次 step 写加一次 final 写。这一点解释了原先看似少约 332.5 个 64 KiB tile 的读写差。

LD.RED 的 max 是同一组 score 的归约结果并返回寄存器，不应在上述**逻辑 TMEM 源数据量**上额外再加一份 score 或 max 数组。它是否有内部事务放大或特殊计数权重，已有 catalog 没有说明，本审查不作硬件粒度断言。

## 消去未知 correction 后，因子恰好为 256

令表内原始计数为 r、w，以共同未知校准因子 α 将其对应到模型逻辑流量：

```text
α × r = S + stats_read + final_O + U
α × w = P + stats_write + U

α = (S − P + stats_read − stats_write + final_O) / (r − w)
  = 1,391,446,425,600 / 5,435,337,600
  = 256（整数精确相等）
```

先乘 256 再只减 S/P 时，读侧 extra=213,596,667,904，写侧 extra=212,223,852,544；其差精确等于：

```text
1,372,815,360 = C × (65536 − 1024)
              = final O read − 额外一次 final stats write
```

再扣除上述 stats 和 final O，读、写两侧独立得到相同 U：

```text
U_read  = 2,067,028,148,224 − 1,853,431,480,320
          − 28,959,866,880 − 1,394,606,080
        = 183,242,194,944 B
U_write = 675,581,722,624 − 463,357,870,080 − 28,981,657,600
        = 183,242,194,944 B
```

一个 warp 的 rescale 覆盖 32×128 个 FP32，读/写各 16384 B，因此**模型推导**的 warp-rescale 次数为 `U/16384 = 11,184,216`，候选机会数为 `4×C×(N−1) = 113,039,360`，模型推导执行率为 **9.89409%**。这是由同一计数和流量假设反解的结果，**不是直接采集的 rescale 事件计数**。把未扣 stats 的 extra 全称为 O correction 会得到约 11.45% 的偏高估计。

## 结论边界和既定复核

这次精确闭合支持“在当前 native kernel 的这份报告中，表内读写计数与所列逻辑 payload 相差共同因子 256”的解释；不能凭一份样本证明 NCU 官方单位有误、推断物理 transaction 大小，或将换算值除以时间直接称作真实 TMEM 带宽/利用率。`sm__inst_executed_pipe_tmem.sum` 也有独立的指令/pipe 覆盖范围，不能与这两个 payload 模型相互冒充。

后续仅使用已经安排的 native/allhw、S=170100/510300 普通计数结果复核：同一组逻辑公式是否都给出 α=256、扣除已知项后的 correction 读写是否一致、warp-rescale 反解是否非负且不超过候选机会。allhw 仍是正常 FA 语义，可比较其推导率；任一不闭合即保留原始计数并收回统一换算假设。不为此增加 GPU 微基准。
