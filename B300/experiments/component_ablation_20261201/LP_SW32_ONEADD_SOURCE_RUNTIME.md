# LP：独立 SW32 与 oneadd 源码实验入口

本阶段截至准备时仅做 CPU 文件生成、SHA 核验、语法检查和审查。GPU 由主任务统一安排；默认命令只打印计划，必须显式 `--run` 才会运行。没有修改原仓库或已安装包，也没有修改旧 accuracy、identity、性能记录。

## 正确数学的 SW32

`lp_sw32_overlay_v1` 包含完整独立 Python 包 `hw32/lp_fa4` 和 `sw32/lp_fa4`。唯一源代码差异是在 `flash_fwd_sm100.py` 的可选 LD.RED atom 构造条件加入编译期 `False`。普通 x32 score 读与软件 max 是原实现已有分支；`self.is_sm103` 的所有引用保持原样，因而没有连带更改 SM103 exp 策略。

| 产物 | SHA256 |
|---|---|
| overlay manifest | `d394bb4a44dff0b524a6f61c67c775098672c6c9bcf602a9922a3746094e0b9e` |
| hw32 kernel | `13a0d60b47a5a21743f3a536d9cfb9d4c5afa01ac7b99cb0b65efce9822565ed` |
| sw32 kernel | `af74158f4aa492d288e39f05ec956978bd7a2ffb212f49edbcc3c114dfeaf2ea` |
| smoke driver | `571a0518f0e201d40f1a8dec8cbb22ab61716fa901161f0e6efe94c89ff0891a` |
| CPU source archive | `5e086780f8ac916c545443f66b445ce8a468b7c24d73c827f8ff6a77e7d2981b` |

在远端实验根下，使用 LP 环境的 Python 启动外层。worker 会沿用同一个解释器：

```bash
/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201/.venv-cu13/bin/python run_lp_sw32_smoke.py --overlay lp_sw32_overlay_v1 --out-dir lp_sw32_smoke_q8193_v1 --run
```

最短流程为 H40、q8193；完整非对齐小长度可另加 `--sequences 127 129 257 8193` 并使用新输出目录。每个 arm/shape 是全新进程；分别记录原 BF16 与实际 Q/K/V payload、scale SHA。磁盘 JIT cache 必须关闭且内存 cache 初始为空，加载的 LP Python 文件必须来自选定 overlay 并逐份对照 manifest。每个 worker 做原调用、重复调用、AOT 原字节重载调用共三次 attention，然后与原 BF16 输入的 FP32 golden 比较。父进程从保存的实际 BF16 字节比较两个 arm，记录不同元素数、max_abs 和 relativeL2，要求逐位一致才能生成 SW32 门。

AOT 导出保留完整 cubin、SASS、资源用量、函数字节 SHA。SW32 要求无 `LDTM.STAT` 且存在软件 `FMNMX`；hw32 q8193 要求四个硬件 max site。这只是基础结构门；之后仍须将 hw32 完整 cubin 与既有基线比较，并对实际加载模块进行 NCU identity。新编译可能改变寄存器、spill、排程，不能凭源码控制点相同就假定资源相同。

## oneadd_keep_loads 与匹配 SW32 控制

`lp_oneadd_source_overlay_v1` 从上述 sw32 原字节复制 `matched_sw32_native`；诊断 arm 只修改 kernel 和 softmax 两个文件。

- 首 KV 继续原 masked softmax，初始化有限 row_sum 和 row_max。
- 稳态保留每个 score 的普通 x32 TMEM 读取；每元素执行有副作用标记的 `add.rn.f32 S, 1`，结果进入原 FP8 转换和 P 写回，使 QK/score loads 仍有真实数据依赖。
- 稳态 `acc_scale=1`，row_max 和 row_sum 冻结在初始化值；保留 scale TMEM 写、stats 发布、P 写、fence、全部 acquire/release 和 phase 翻转。
- builder 自动核对所有原 kernel 的同步和 copy 调用行顺序完全相同。源代码检查不能替代实际 SASS/counter。

| 产物 | SHA256 |
|---|---|
| oneadd source manifest | `338004fecb8ed200231e7df840b2aa0b2e689a3bdcb3b58e0dae8250aeed6cdc` |
| oneadd builder | `ac24de993d46d8f15f96e567989e9d77f2ae40e1dcbdfef7f9535fc623a90696` |
| oneadd smoke driver | `8081725b836fbcf07596994b2ac55dd1fe440b59fe378b72ff1323337aeb16cc` |

SW32 smoke 通过后才运行：

```bash
/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201/.venv-cu13/bin/python run_lp_oneadd_source_smoke.py --overlay lp_oneadd_source_overlay_v1 --sw32-smoke lp_sw32_smoke_q8193_v1/smoke.json --out-dir lp_oneadd_source_smoke_q8193_v1 --run
```

matched arm 要求与之前 SW32 的输入、输出和完整 cubin 相同。oneadd 要求有限、重复一致、AOT 重载一致；仍记录对 FA golden 的误差，但不要求 FA 数学相等，也不声称正确 FA。基础静态门要求两 arm 的普通 x32 score load 数量相同且至少 8 个、UTCQMMA 数量相同、oneadd 至少 128 条逐元素 scalar add、EX2 数量减少。若门失败保留产物并审计，不自动放宽门。

之后分别对新 cubin 识别 correction 两个循环 guard，不能沿用旧 PC。固定 skip/execute 策略、NCU 实际加载身份和两 H40 大 shape 的动态 MMA/访存计数仍待完成。oneadd 的 skip/execute 应逐位相同，可用于检查固定 O 控制。所有性能必须在这些门后单独采集，不能从 smoke 时长推算。

两个 runner 使用现有 own-process watchdog：起跑前观察空档，执行期记录其他进程与实际/配置时钟，不调频。监控覆盖整个进程，不等于 kernel 内精确采样或独占证明。
