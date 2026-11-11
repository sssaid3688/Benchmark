# Hadamard_small_opti：B200 小 shape 优化

此分支保存已在 B200 上验证的 BF16 → Hadamard → NVFP4 列量化主 kernel 优化。
仍执行真实 MMA、TMEM 读取和 NVFP4 量化，保持 FP4 与 scale 输出布局。

## 验证范围

| idx | BF16 输入 shape |
|---|---|
| 0 | 8192×2048 |
| 1 | 8192×4096 |
| 2 | 16384×2048 |

使用 columnwise-only、NVTE_USE_FAST_MATH=1、非 stochastic rounding、
optimize_for_gemm=False，保留默认前置 AMAX，不清空 L2、不强制 HBM。
优化入口会拒绝超出这个验证范围的 shape 或模式。

## 主要改动

- 每个 CTA 处理预分配 tile，移除动态 CLC 领取任务与相应同步。
- 256 threads/CTA、单量化组；TMA 3 级，动态 SMEM 99328 B。
- TMEM 分配 256 列，匹配累加器环与消费者步进；初始寄存器预算允许两个 CTA。
- TMEM 分配完成后提前释放分配许可；TMEM 数据仍在消费者完成后才释放。
- 提前读取 AMAX，与初始化重叠；两个相邻 4 B scale 写合并为一次 8 B 写。
- 共享内存 carveout 已在源码中设置为 100%，无需实验用的额外 interposer。

src/doublewarp_fusion.cu 是优化版；
src/baseline_doublewarp_fusion.cu 保留原版用于逐字节对照。

## 构建

需要已运行的 B200 容器、CUDA 13.x、PyTorch、Transformer Engine Python 模块，
以及配置完成的 TE build/cmake/build.ninja。
CUTLASS 与 TE 私有头使用该 TE 构建环境的版本；3rdparty/ 仍为参考头文件。

默认环境：

~~~bash
export CONTAINER=te-base
export TE_ROOT=/workspace/hadamard_opti/TransformerEngine
cd Hadamard
bash scripts/deploy_and_build.sh
~~~

构建脚本从现有 ninja 配置提取编译/链接参数，重编 Hadamard 对象，
并链接一份完整的私有 TE 库。不会覆盖 TE 原源码、原对象或已安装库。

默认产物在容器：

~~~text
/tmp/benchmark_hadamard_small_opti/optimized/
  libtransformer_engine_hadamard.so
  hadamard.o
  build.log
  build_receipt.json
~~~

可用 HADAMARD_BUILD_DIR 修改容器内输出目录。
构建日志和 SHA-256 记录保存在该目录中。

## 运行

~~~bash
# 精确统计主 kernel，排除 5 次预热；保留每次调用的前置 AMAX
bash run.sh --nsys --shape-idx 0 --warmup 5 --iters 30
bash run.sh --nsys --shape-idx 1 --warmup 5 --iters 30
bash run.sh --nsys --shape-idx 2 --warmup 5 --iters 30

# CUDA event 模式：三个小 shape
bash run.sh
~~~

run.sh 通过 LD_PRELOAD 加载私有库。Nsight 报告写入本地 nsys_reports/，
打印主 kernel 的中位数和逻辑有效吞吐。
CUDA event 模式包含 AMAX、主 kernel 和 launch 间隙，不可当作主 kernel 时延。

有效吞吐分子是 BF16 输入、FP4 输出与 scale 的逻辑总量：
M×K×(2+0.5+1/16) bytes。输入可能命中 L2，因此该数值不是实测 HBM 带宽。

## 与原版核对

~~~bash
HADAMARD_VARIANT=baseline bash scripts/deploy_and_build.sh
python3 scripts/verify.py --output results/validation_local.json

# 也可运行原版的三个小 shape
HADAMARD_VARIANT=baseline bash run.sh --nsys --shape-idx 1
~~~

验证脚本分别启动原版和优化版进程，比较三个 shape、
随机种子 17/91 及全零输入，共 9 个 case 的 FP4 和 scale SHA-256。
自定义构建目录时，用 verify.py --baseline-dir ... --optimized-dir ... 指定对应目录。

## 数据与结论

此前独立复测的主 kernel 中位数：

| Shape | 原版 µs | 优化版 µs | 优化版有效 TB/s |
|---|---:|---:|---:|
| 8192×2048 | 7.680 | 6.272 | 6.855 |
| 8192×4096 | 12.640 | 10.304 | 8.345 |
| 16384×2048 | 12.800 | 10.320 | 8.332 |

每格 60 个 Nsight Systems 样本，时间不含 AMAX；
这是历史参考结果，实际数值随环境变化。

逐项回退中，恢复动态 CLC 的损失最大，但存在强交互：
原资源配置可以受益于 CLC，新并发配置适合静态调度。
不能把回退差值相加或解释成各部件独立执行时间。

原始参考时延、回退汇总和交叉实验数据位于 results/。
详见 [实验说明](docs/RESULTS.md)。
