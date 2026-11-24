# B300 MXFP8 FA 精度排查与修复

## 范围和环境

修复和回归针对 B300 的 `op6static2sm_no_e2rsf_fa4mufu_b200_blackwell_fmha_mxfp8` 前向内核，Q、K、V 头数相同，D=128。B300 SXM6 AC，驱动 580.196.07，CUDA 13.0，架构 sm_103a。不涵盖不同头数的 GQA/MQA；本轮未验证 varlen 和 persistent 模式，随机回归不代表所有输入均有数学证明。

## 偶发 NaN 的原因

score 的 128 列占用一组 TMEM 空间，两个 softmax 组分别读 score 的 [0,64) 和 [64,128)。P 的压缩结果复用 score 所在的 TMEM：两组分别写 [32,48) 和 [48,64)。因此第二组的 P 写入与第一组尚未读完的 score 重叠。

原先的流水没有确保两组均完成 score 的读取，第二组可能先写 P，导致第一组把 P 的位模式当成浮点 score。失败时实际打印到：

```text
[B300_SOFTMAX_BAD] row=4193 sum=nan max=176297
[B300_STATS_BAD]   row=4193 sum=nan max=176297
```

相同输入存在运行时序差异，会有通过与失败两种结果；调试打印也可能改变时序。此前对 8192、8193 各做 12 次交替对照，原版分别通过 5、2 次，加入 score 读取同步的实验版分别通过 12、12 次。

修复在两组读取 score 后先等待 TMEM 读完成，再通过 CTA 内屏障等待两组均完成读取，然后才允许写入 P。另外，最终 row-sum 复用 max-chain 交换区，在覆盖前也让两组同步，确保最后一次 chain 读取完成。

## 因果掩码和全遮挡行

- 双 CTA 合作时，原代码各自按不同的 query tile 决定 KV 循环次数，造成两个 CTA 流水次数不一致，129 等长度会超时。修复后两者以合作块较晚 query tile 的界限执行相同次数，较早 CTA 对额外 tile 执行掩码。
- Q 尾部对齐且 Q>K 时，偏移为负。score 坐标可能是无符号数，原比较产生无符号绕回，使本应遮挡的 score 被保留；修复时先转成有符号宽整数再运算。
- 有掩码的 tile 不能直接使用加载原始 score 时生成的硬件 max：被遮挡元素不应参与最大值。修复后 masked tile 对掩码后的寄存器值归约。
- 全遮挡行的 sum 为 0：内核和 MXFP8 参考均使用归一化系数 0，输出 O=0、LSE=-inf。

## 验证

使用仓库中的 `tests/test_fa_accuracy.py`：相同头数共 43/43 次通过，覆盖长度 1、127、128、129、255、256、257、4095、8192、8193、16385，包含 batch=2、Q/K 不同长度、两种 causal 对齐方式和全遮挡行。8192 与 8193 的 H=16 测试各重复 12 次。脚本检查进程返回值及 O、LSE 两项参考比较，并对超时判失败。

多随机种子测试在临时测试驱动中通过环境变量改变初始化种子，内核和参考代码与最终版本一致。长度 1023、4095、8192、8193、16385 各测种子 0、1、7、42、2026、9999，共 30/30 通过。30 次中 O 的最大绝对误差最大为 0.004456，LSE 的最大绝对误差最大为 0.000015。比较依据为仓库的 MXFP8 参考实现及其阈值，并非无限精度证明。

前向长序列 smoke/performance 测试，B=1、H=40、D=128、warmup=1、iterations=3：170100 为 1747.11 TFLOPS，510300 为 1724.80 TFLOPS。这两项未启用 golden，不能当作精度验证。

## 文件

- `collective/sm100_fmha_fwd_mainloop_mxfp8_n128_pvmx.hpp`：TMEM 读取同步、mask 后最大值和全遮挡归一化。
- `collective/fmha_fusion.hpp`：合作 CTA 的循环次数和有符号因果比较。
- `reference/fmha_fwd_reference_mxfp8_sfp.hpp`：参考实现的全遮挡归一化。
- `tests/test_fa_accuracy.py`：形状、边界与重复回归。
