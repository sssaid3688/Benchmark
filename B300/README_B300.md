# B300 算子构建与运行

路径基准：`/home/ubuntu/workwpace/oyhj/Bench`，GPU 是 `sm_103a`。

## FA

```
cd /home/ubuntu/workwpace/oyhj/Bench/B300
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_COMPILER=/usr/local/cuda/bin/nvcc -DCUTLASS_NVCC_ARCHS=103a -DCUTLASS_NVCC_ARCHS_ENABLED=103a
cmake --build build --target 1ctab200_blackwell_fmha_mxfp8 -j 4
./run_fa_b300.sh --b=1 --h=16 --q=8193 --k=8193 --d=128 --mask=no --verify --warmup_iterations=0 --iterations=1
```

默认 wrapper 选择 1-CTA；2-SM 优化内核在 8193×16 多次产生 NaN，不能用于正确性要求。1-CTA 的 causal 1024 测试 90 秒超时，wrapper 明确拒绝 causal。示例验证覆盖范围见本地分析文档，并非所有输入均有保证。

## FAG

```
cd /home/ubuntu/workwpace/oyhj/Bench/B300
cmake -S FAG -B FAG/build -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_COMPILER=/usr/local/cuda/bin/nvcc -DCUTLASS_NVCC_ARCHS=103a -DCUTLASS_NVCC_ARCHS_ENABLED=103a
cmake --build FAG/build --target fag_cand_colloop_exact fag_bwd_fp8_1sm -j 4
FAG/run_b300.sh --b=1 --h=16 --q=8192 --k=8192 --d=128 --d_vo=128 --mask=no --verify --stability-runs=3 --iterations=1 --verbose
FAG/run_b300.sh --b=1 --h=16 --q=16834 --k=16834 --d=128 --d_vo=128 --mask=no --verify --stability-runs=3 --iterations=1 --verbose
FAG/run_b300.sh --b=1 --h=16 --q=32768 --k=32768 --d=128 --d_vo=128 --mask=no --verify --stability-runs=3 --iterations=1 --verbose
```

`B300/cutlass` 指向 `../cutlass`。wrapper 对不符合 2-SM 限制的形状选择 1-SM residual，2-SM 使用 cluster fence 的保守版本。上述三个目标形状均通过各自参考比较和 3 次逐位稳定性检查；其他类型、掩码和输入分布应另行验证。

## Hadamard

使用容器 `b300-hadamard`，镜像 `nvcr.io/nvidia/pytorch:26.01-py3`，容器内更新 `nvidia-cudnn-frontend>=1.25` 并编译安装 TE v2.18；构建源 `B300/TransformerEngine` 的 fusion 源文件为 `B300/Hadamard/src/doublewarp_fusion.cu`，编译架构 103a，记录见 `results/te_build_retry.log`。容器挂载仓库至 `/bench`。可用 `sudo docker start b300-hadamard` 恢复容器。重建环境的主要步骤如下（请确认容器名称未被占用）：

```bash
cd /home/ubuntu/workwpace/oyhj/Bench/B300
# 如果 TransformerEngine 尚不存在，执行：
# git clone --branch v2.18 --depth 1 https://github.com/NVIDIA/TransformerEngine.git TransformerEngine
# git -C TransformerEngine submodule update --init --depth 1 3rdparty/cutlass
sudo docker pull nvcr.io/nvidia/pytorch:26.01-py3
sudo docker run -d --name b300-hadamard --gpus all --ipc=host \
  -v /home/ubuntu/workwpace/oyhj/Bench:/bench -w /bench/B300/Hadamard \
  nvcr.io/nvidia/pytorch:26.01-py3 sleep infinity
sudo docker exec -e PIP_CONSTRAINT=/dev/null b300-hadamard \
  python -m pip install --upgrade 'nvidia-cudnn-frontend>=1.25.0'
cp Hadamard/src/doublewarp_fusion.cu TransformerEngine/transformer_engine/common/hadamard_transform/row_cast_col_hadamard_transform_cast_fusion.cu
sudo docker exec -w /bench/B300/TransformerEngine -e PIP_CONSTRAINT=/dev/null \
  -e NVTE_FRAMEWORK=pytorch -e NVTE_CUDA_ARCHS=103a -e NVTE_WITH_NCCL_EP=0 \
  -e NVTE_BUILD_MAX_JOBS=8 -e NVTE_BUILD_THREADS_PER_JOB=1 b300-hadamard \
  python -m pip install --no-build-isolation --no-deps .
```


```
sudo docker exec -w /bench/B300/Hadamard -e NVTE_USE_FAST_MATH=0 b300-hadamard python verify_unfused.py 8192 4096 0
sudo docker exec -w /bench/B300/Hadamard -e NVTE_USE_FAST_MATH=0 b300-hadamard python verify_logical_padding.py
sudo docker exec -w /bench/B300/Hadamard -e NVTE_USE_FAST_MATH=0 b300-hadamard python benchmark_logical_shapes.py --m 170100 --k 5120
sudo docker exec -w /bench/B300/Hadamard b300-hadamard python scripts/kernel_bw_breakdown.py 0 1
```

精确模式与未融合 reference 在所测试形状上 FP4、scale、amax 全字节一致。fast-math 模式不同，须评估其误差。逻辑行长度会补齐到 64 的倍数，输出裁剪为逻辑尺寸。原脚本用 B200 的 8.0 TB/s 计算利用率，B300 不应沿用该百分比。

NCU、NSYS、测试和消融记录在 `B300/results/`。消融构建会故意破坏数学结果，只可用于性能分析。
