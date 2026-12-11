# LP-FA4 MXFP8：完整 score exp 替换对照

两个 H40 shape 均完成主 kernel 性能及普通计数器采集。完整 score exp 换为 max(x,1) 后，本批时延变化在约 1% 内；O 全跳过时周期反而增加约 1%，O 全执行时周期基本不变。**该实验没有观察到明显收益，但替代 max 本身有成本，不能据此证明删除 exp 的零成本收益为零。**

本轮是数学诊断，不是可用于模型推理的优化：score 的指数变成简单 max，其他 softmax 和流水工作保留。正确 FA 的时延仍应引用原生动态 O 的独立结果，不能把这里的全跳过或替换版作为正确 FA 成绩。

## 主 kernel 时延与周期

B=1、H=40、D=128，S 如下。每批预热 10 次，正式 2 次；表中取两个 NSYS kernel 设备起止时间的最小值，不含初始化、host 循环、启动前等待。NCU 是独立捕获，其频率不能跨批次用于精确修正 NSYS。正的“减少”代表改善。

| S | 固定 O | 原 exp ms | 替换 exp ms | 时延减少 | elapsed cycles/步 前→后 | 周期减少 | TC active 前→后 |
|---:|---|---:|---:|---:|---|---:|---|
| 170100 | skip | 248.073571 | 250.382415 | -0.931% | 1699.953 → 1723.163 | -1.365% | 60.24% → 59.43% |
| 170100 | execute | 300.835197 | 298.669827 | 0.720% | 2258.969 → 2256.934 | 0.090% | 45.33% → 45.37% |
| 510300 | skip | 2435.296932 | 2447.344115 | -0.495% | 1699.358 → 1720.274 | -1.231% | 60.26% → 59.53% |
| 510300 | execute | 2855.587871 | 2850.476906 | 0.179% | 2260.560 → 2253.934 | 0.293% | 45.30% → 45.43% |

一个逻辑步 W 对应一个双 Q / KV tile，W=40×ceil(S/256)×ceil(S/128)。elapsed cycles/步 = SM 平均 elapsed cycles×148/W；它是归一化全 kernel 周期，不是单 CTA 的某条指令延迟。TC active 也不是有效 FA FLOPS 相对规格峰值的利用率。

| S / O | control 全部 ms | 替换版全部 ms | 同次 NCU MHz 前→后 | TMEM active 前→后 |
|---|---|---|---|---|
| 170100 / skip | [248.073571, 261.5014] | [250.382415, 263.89646] | 1614.607 → 1624.769 | 71.95% → 72.34% |
| 170100 / execute | [300.835197, 310.07283] | [298.669827, 308.238633] | 1781.683 → 1789.541 | 58.71% → 58.95% |
| 510300 / skip | [2435.296932, 2445.60558] | [2447.344115, 2470.257323] | 1484.587 → 1485.495 | 71.99% → 72.45% |
| 510300 / execute | [2863.804137, 2855.587871] | [2850.476906, 2863.253004] | 1679.513 → 1681.342 | 58.67% → 59.02% |

## 只替换目标工作的证据

源码只改 SoftmaxSm100.apply_exp2_convert 的硬件 exp 分支，加入带真实输入输出依赖的 volatile max(x,1)。row_max 的 LD.RED、scale/subtract、row_sum、P 的 FP8 转换和 O 的 rescale exp 全部保留。原生输出数学变化仅沿 P 和 row_sum 传播；固定 O 条件体执行策略以排除跳过率变化。

完整函数均为 4048 条指令、REG128、STACK0、LOCAL0，无 LDL/STL。两个 O guard 在各自编译结果中做精确两个字节的谓词修改，控制字段保持；每个 guard 的原 64 条 FMUL2、8 条 LDTM.x16、8 条 STTM.x16 及周围通知仍在。

| 静态 opcode | 原版 | 替换版 |
|---|---:|---:|
| MUFU.EX2 | 257 | 1 |
| FMNMX | 7 | 263 |
| MOV | 87 | 83 |
| IMAD.U32 | 62 | 66 |

256 条被替换的 score EX2 分布于 prologue 和稳态各 128 条；剩余 1 条属于 local_scale / O rescale，不能删除。四条 MOV 变为 IMAD.U32 的 uniform-to-GPR 搬运，softmax 内部寄存器分配和调度发生变化；因此这不是完全固定排程的单指令删除。

所有其他 opcode 数量完全相同，包括 48 条 UTCQMMA、24 条 UTCCP、12 条 TMA load、4 条 TMA store、4 条普通 score LDTM.x32、4 条 LD.RED x32、8 条 P STTM.x8，以及全部 FFMA/FADD/FMUL、128 条 FP8 pack、128 条 BF16 pack 和同步指令。MMA、TMA 和 correction 角色的机器字节完全相同；940 条机器指令的差异全部限制于 softmax 角色及其慢等待辅助段。

逐寄存器数据流审查确认每个替换 max 的真实输入来自相应 FFMA2 score 缩放结果。稳态跨三次迭代达到相同活跃寄存器集合；变化仅进入 row_sum、P 转换及 P 写入，未进入同步地址/phase、MMA 或 TMA 操作数地址。函数尾部剩余变化仅进入 row_sum 的 STS。慢等待分支允许无读依赖的安全覆盖，未将 score 传播到 barrier。

## 动态工作量与输出门

每个正式 shape 都重新编译，完整 cubin 与小 shape 的门一致。NCU 报告内实际加载的完整函数字节和 canonical source 逐项匹配，不仅比对磁盘文件。每个固定 O 配对的实际 FP8 ops、tensor 指令、raw TMEM 读写完全相等：

| S / O | FP8 ops | tensor instructions | raw TMEM read | raw TMEM write |
|---|---:|---:|---:|---:|
| 170100 / skip | 593098073702400 | 565622400 | 18396134400 | 4807577600 |
| 170100 / execute | 593098073702400 | 565622400 | 36482432000 | 22893875200 |
| 510300 / skip | 5335207032913920 | 5088049920 | 165401821440 | 43247786240 |
| 510300 / execute | 5335207032913920 | 5088049920 | 328178581760 | 206024546560 |

12 个 smoke worker 覆盖 H40 的 S127/257/8065/8193，以及 S8193 的三种 O 策略；各 20 次重复均有限、逐位稳定。非 skip 的 AOT/强制执行与同臂未修改 O guard 的基线逐位相同。每组原 BF16 Q/K/V 的完整 hash 匹配。原生 control 用 chunk128 的 FP32 golden 验证 LP 质量门；替换版只验证诊断运行稳定，未声称正确 attention。

原生 control 的逐 shape 质量记录：

```json
[
  {
    "shape": [
      1,
      40,
      8193,
      128
    ],
    "seed": 0,
    "quality": {
      "finite": true,
      "cosine": 0.9985424876213074,
      "sqnr_db": 25.35579399654441,
      "relative_l2": 0.05397719351881935,
      "max_abs": 0.009666471742093563,
      "rmse": 0.0009851751383394003,
      "reference_max_abs": 0.147447869181633,
      "pass": true
    }
  },
  {
    "shape": [
      1,
      40,
      127,
      128
    ],
    "seed": 13,
    "quality": {
      "finite": true,
      "cosine": 0.9987069964408875,
      "sqnr_db": 25.87472647639924,
      "relative_l2": 0.05084680585561024,
      "max_abs": 0.06999897956848145,
      "rmse": 0.007277897093445063,
      "reference_max_abs": 1.7887489795684814,
      "pass": true
    }
  },
  {
    "shape": [
      1,
      40,
      257,
      128
    ],
    "seed": 13,
    "quality": {
      "finite": true,
      "cosine": 0.9986538887023926,
      "sqnr_db": 25.70158140146271,
      "relative_l2": 0.051870559190131026,
      "max_abs": 0.08884519338607788,
      "rmse": 0.005299939773976803,
      "reference_max_abs": 0.8968032598495483,
      "pass": true
    }
  },
  {
    "shape": [
      1,
      40,
      8065,
      128
    ],
    "seed": 13,
    "quality": {
      "finite": true,
      "cosine": 0.998538613319397,
      "sqnr_db": 25.344702423432516,
      "relative_l2": 0.05404616450857786,
      "max_abs": 0.0135219506919384,
      "rmse": 0.000993084628134966,
      "reference_max_abs": 0.16665369272232056,
      "pass": true
    }
  }
]
```

全部 32 个记录通过原监控或单独的严格空行 schema 复核；其中 14 个原始 eligible 为 true，其他原始标签未改。复核只接受同次有表头参考行一致的 GPU0 加 11 个横线、返回码 0、无 stderr、无 foreign PID；保留完整进程窗口及 1 秒 padding。采样不能证明绝对独占。未停止其他进程，未设置 clock 或 power。

## 对瓶颈判断的影响

固定 O 后没有看到明显的 exp→max 收益，因此“B300 的 exp 吞吐增长会直接让整个 FA 接近等比例加速”不符合本组观测。剩余 row_sum、score 读取、P 转换/发布、O 校正及其握手仍组成依赖链；MMA warp 能否持续拿到下一份 P/O 就绪条件比某个算术单元的标称吞吐更关键。该解释与此前等待后移只在 constant-P 诊断中有收益、在完整 FA 中变成其他等待的实测一致。

max(x,1) 仍消耗算术资源，且重编译改变了 softmax 内部调度。接下来用输入直通对照检查替代 max 的成本；只有确认非目标运算保留后才正式计时。匹配 TMA 供给和严格 score-load-only 仍是独立未完成项，不能由本轮结果唯一指定残余瓶颈为 SMEM、TMEM 或 HBM。

## 文件与复现

- prepare.py / overlay_v1/score_exp.patch：源级单组件改动。
- worker.py / run.py / suite.py：输入、编译导出、固定 O、观察空闲窗口、设备计时。
- gate.json / dataflow.json：输出、完整二进制及寄存器依赖证据。
- summary.json：全部配对数据；每个 worker 的原始 JSON、SASS、cubin、NSYS/NCU 原报告及采样均保留。
- figures/full_score_exp_comparison.png / .svg：双 shape 固定 O 的周期与全部设备时延样本。

原版 cubin SHA256：`1fa1d5c2e94186237a40fe87f438dc0cc5d409871be87ed132bc046ec3ef4145`。

替换版 cubin SHA256：`c774058d9e28b1e7d2b4298b55deb39bd8c22742b53e7fe137d0bebc6902409d`。

汇总 JSON SHA256：`f8c134da9f3dbe41f3f26be672917536d13c5dec9e6050c8a8785d188e09bd8b`。
