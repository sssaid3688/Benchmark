# Benchmark：B300 Bench 文件整理

本分支 `B300-bench-20261211` 整理 B300 服务器 `/workspace/oyhj/Bench` 下的项目文件。保留已有 B300 精度修复，以及 FA、FAG、Hadamard 的源码、运行脚本、实验方法和结果文档。

## 算子入口

| 内容 | 目录 / 入口 |
|---|---|
| B300 FA（项目自身实现） | [B300/b200_blackwell_fmha_mxfp8](B300/b200_blackwell_fmha_mxfp8/) · [run_fa_b300.sh](B300/run_fa_b300.sh) |
| B300 FAG / FP8 attention backward | [B300/FAG](B300/FAG/) · [run_b300.sh](B300/FAG/run_b300.sh) |
| B300 Hadamard | [B300/Hadamard](B300/Hadamard/) · [核心源码](B300/Hadamard/src/doublewarp_fusion.cu) |
| B300 使用说明 | [README_B300](B300/README_B300.md) · [精度修复说明](B300/FA_accuracy_debug_zh.md) |
| B200 / 原始源码 | [FA](FA/) · [FAG_FP32](FAG_FP32/) · [Hadamard](Hadamard/) |
| LD.RED / 流水模型实验 | [ldred_model_20261127](B300/experiments/ldred_model_20261127/) |
| 组件消融 / 打点与分析 | [component_ablation_20261201](B300/experiments/component_ablation_20261201/) |

`experiments` 中包含有意改变数学的消融和探针版本，应结合各自报告理解；完整算子的入口在上表。历史实验脚本保留当时的环境路径，本次整理不修改其计算代码，也没有重新测量GPU性能。

## 获取代码

```bash
git clone --branch B300-bench-20261211 --recurse-submodules https://github.com/sssaid3688/Benchmark.git
cd Benchmark
```

CUTLASS 保留为原仓库子模块，提交固定为 `2e602843e75100d0e03934efb386b3e1e35d7907`；未将某台机器的绝对路径符号链接上传替代子模块。

## 本次范围

三个来源工作副本是同一Git历史：`Benchmark` → `Benchmark_b300_accuracy` → `Benchmark_b300_ldred_model`。以最后一个已提交版本为基础，加入筛选后的未提交源码、脚本、报告、图和小型结果摘要，避免重复上传三个仓库目录。

新增内容不包含Python环境、wheel缓存、目标文件/动态库、cubin、大型输出张量、Nsight原始报告和SQLite采集数据库；已有版本控制中的审计证据保留。部分报告引用的完整原始数据仍在服务器，需要复核原始采集时使用其报告中的路径。

cuDNN FA 独立调用与近期SASS消融位于服务器 `/workspace/oyhj/test_sf/cudnn_comparison`、`/workspace/oyhj/test_sf/cudnn_ablation_20261202`，不属于本次指定的 `Bench` 目录，因此未扩展到这些目录。

[整理说明与验证](B300/publish_20261211/README.md) · [新增文件来源和SHA256清单](B300/publish_20261211/MANIFEST.json)
