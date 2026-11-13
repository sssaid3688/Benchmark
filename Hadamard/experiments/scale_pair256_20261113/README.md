# 128×256：跨两个tile合并scale到32B写回

本分支的 `../../src/doublewarp_fusion.cu` 是已验证的 **pair32** 完整源码。
SHA256：`8dc333494d75f851a05564308dabe8dc459506c466808ff58333404fb97aaa38`。

BF16输入 → 完整Hadamard → 真实NVFP4及E4M3 scale输出；fast-math开启，stochastic rounding关闭。
计算tile保持128×256，输入TMA保持64×128 BF16（16KiB/次）、128B swizzle，
保留3个SMEM输入stage和2个TMEM输出slot。两个epilogue group各算相邻256列，
用2KiB SMEM和两次组间barrier交接scale，由第二组将32B scale一次写回。
FP4仍即时输出，TMEM仍在原位置释放，不等待合并scale写完。

`kernels/baseline.cu` 为原50%版本；`kernels/pair16.cu` 使用相同交接机制但分两次16B写回，
用于区分交接/写回组织变化与扩大store宽度的影响。三份源码均为测试时的原始字节。

## 适用范围与验证

100%是 **scale的L1TEX sector有效字节覆盖率**，不是整个kernel的峰值带宽利用率。
新快路径要求sequence为512倍数且当前调度work有完整tile对；其他情况保留原写回fallback。
不满足条件时不能宣称仍达到100%。标准NVFP4外部布局不变。

三版三个大shape的packed FP4和scale原始字节一致；填充前有效前缀逐位一致，新增scale为0。
每版42个边界/输入模式案例memcheck为0 errors，新增两版synccheck也为0 errors，
实际kernel无stack/spill。这里证明相对基线无新增数值差异，不是新的FP32数学参考误差测试。

## 本轮结果（2026-11-13，B200）

每格为主kernel时延μs / 总逻辑有效带宽TB/s，包含BF16输入、FP4及scale输出。

| 实际shape | baseline：50% | pair16：50% | pair32：100% |
| --- | --- | --- | --- |
| 170496×5120 | 325.918 / 6.8634 | 323.935 / 6.9054 | 323.007 / 6.9253 |
| 510464×5120 | 976.606 / 6.8577 | 970.525 / 6.9007 | 969.341 / 6.9091 |
| 680448×5120 | 1308.572 / 6.8223 | 1303.357 / 6.8496 | 1304.860 / 6.8417 |

pair32相对baseline时延下降0.893%、0.744%、0.284%；相对pair16额外改善
0.286%、0.122%、-0.115%。因此全部收益不能归因于sector利用率，100%也没有在所有shape上优于交接对照。
完整机器可读记录见 `summary.json`，源/原构建库哈希见 `provenance.json`。
其中原库哈希对应原构建环境；重新构建因路径等变化可能得到不同库哈希。

## 私有构建（不覆盖已安装TE源或默认库）

需要Linux、B200、CUDA、已配置并构建好的TransformerEngine Ninja环境，以及对应PyTorch扩展。
仅有本仓库的头文件不足以独立构建，TE环境要求见上级历史文档。
在原验证环境使用CUDA 13.x、Python 3.12及PyTorch容器。

```bash
cd Hadamard/experiments/scale_pair256_20261113
export TE_ROOT=/workspace/hadamard_opti/TransformerEngine
export PYTHONPATH="$TE_ROOT${PYTHONPATH:+:$PYTHONPATH}"
python3 build_private.py --variants baseline pair16 pair32
```

脚本从现有Ninja配置读取编译和链接命令，只输出本目录build/下的私有对象与.so，
并显式链接libcuda以支持cuTensorMapEncodeTiled。不会触发默认库重建或覆盖TE源码。
若切换TE/CUDA版本，应重新验证，不要直接沿用本页性能与golden结果。

```bash
for v in baseline pair16 pair32; do
  export LD_PRELOAD="$PWD/build/$v/libtransformer_engine.so"
  python3 measure.py "$v" verify-large
  compute-sanitizer --tool memcheck --error-exitcode 3 python3 measure.py "$v" verify-small
done
for v in pair16 pair32; do
  LD_PRELOAD="$PWD/build/$v/libtransformer_engine.so" \
    compute-sanitizer --tool synccheck --error-exitcode 4 python3 measure.py "$v" verify-small
done
unset LD_PRELOAD
```

golden文件来自本轮基线，使用固定seed=1729及TE固定Hadamard sign mask。
verify-large分配BF16原输入和零扩展输入，然后比较原区域，并核对输出原始字节哈希。
小shape的scale分配可能将hidden补齐到128等边界（例如有效64行却分配128行）；
verify-small只校验逻辑有效区 `[hidden, sequence/16]`，不把未写入的allocation padding当成数值输出。
golden_small.json的有效scale哈希由同一未改动基线重新生成，且42例FP4哈希与原实验记录逐项一致。
新增的可移植脚本与原实验使用相同配置和案例；本页历史性能来自原采样脚本，不冒称重新采集。

## 最新计时方法

只用Nsight Systems主kernel `row_col_rht_gemm_device` 的GPU end-start；起止必须均落在正式
MEASURE/BURST NVTX区间。CPU launch、排队、间隙、预热、输入填充和amax辅助kernel均排除。
每轮每shape为3×300连续正式样本+30个空闲0.2s后的正式单次样本，共930。
每版正序、反序两轮合计1860有效单次样本，最终取所有单次样本最小值。

在独占、已协调好的GPU上执行（不要与其他任务同时运行；必要时用站点统一的GPU锁）：

```bash
mkdir -p results
for spec in baseline:0 pair16:0 pair32:0 pair32:1 pair16:1 baseline:1; do
  v=${spec%:*}; r=${spec#*:}; tag="results/${v}_r${r}"
  LD_PRELOAD="$PWD/build/$v/libtransformer_engine.so" \
    nsys profile --trace=cuda,nvtx --sample=none --cpuctxsw=none \
      --capture-range=cudaProfilerApi --capture-range-end=stop --force-overwrite=true \
      -o "$tag" python3 measure.py "$v" timing
  nsys export --type sqlite --force-overwrite=true --output "$tag.sqlite" "$tag.nsys-rep"
done
python3 extract_min.py results/*_r?.sqlite
```

每个variant/shape应得到1860样本。extract_min.py输出最小样本的SQLite文件、NVTX标签及GPU起止时间戳。
本轮记录应用时钟设置1965MHz、显存3996MHz、功率上限1000W，但不保证实际SM全程固定频率。
1157个监测样本未见多计算PID，选中9个最小样本无其他kernel重叠；这不保证排除所有短暂干扰。

带宽：`rows * 5120 * (2 + 0.5 + 1/16) / (min_us * 1e6)`，十进制TB/s。
它不是NCU物理HBM带宽；不计Hadamard小矩阵/调度元数据等辅助流量。
填充为170112→170496、510336→510464、680448不变，主分子包含填充后实际处理流量。

## NCU独立核对（其时延不用于上表）

```bash
LD_PRELOAD="$PWD/build/pair32/libtransformer_engine.so" \
  ncu --target-processes all --kernel-name regex:row_col_rht_gemm_device \
    --launch-skip 20 --launch-count 1 --cache-control none --clock-control none \
    --metrics l1tex__t_sectors_pipe_lsu_mem_global_op_st.sum,l1tex__t_requests_pipe_lsu_mem_global_op_st.sum,launch__registers_per_thread,launch__shared_mem_per_block_dynamic \
    python3 measure.py pair32 ncu --shape-index 0
```

三个shape下，scale sector事件由3,409,920/10,209,280/13,608,960减为
1,704,960/5,104,640/6,804,480。通过扣除100%覆盖的对齐FP4输出sector推导scale事件，
再用scale字节/(scale事件×32B)验证50%→100%。这些不是唯一地址数或物理DRAM事务数。
pair16与baseline的全局store计数相同。动态SMEM由197632B增至199680B。

本目录不提交大型.so、对象、原始SQLite/nsys报告或本机凭据；它们留在原实验环境。
