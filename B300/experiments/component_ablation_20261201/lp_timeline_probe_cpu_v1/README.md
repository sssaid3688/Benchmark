# LP-FA4 globaltimer 最小流水探针

状态更新（2026-12-02）：主代理已运行 smoke_v1，H40 的127/129/257/8193全部精度PASS，off/on逐位相等，8193真实探针两个窗口完整。实际导出的off主函数与原baseline机器码完全相同；probe增加线程局部内存访问和控制流，H40实测约25%–28%扰动，**不能将v1局部等待占比当作原baseline组件占比**。具体见 `ACTUAL_AUDIT.md`。本子任务只执行CPU审计/归档，所有GPU由主代理启动。目录独立，不修改upstream、原bench driver或已有gate。

`build_overlay.py` 复制完整 `lp_fa4` 包，只修改 `cute/mxfp8.py`、`cute/interface.py`、`cute/flash_fwd_sm100.py`。原始三个 SHA 必须与 manifest 一致；输出目录必须不存在。`run_probe.py` 默认只是计划，不导入 torch/CuTe。只有显式 `--run` 才进入 GPU 路径。

## 参数及路径

aux_data 不适合作为探针输出：external MX 路径明确拒绝它，开启 aux 还会改变 score 向量化。这里新增专用连续 `int64[3072]` 参数，位于 stream 之前；on/off 均传真实 buffer，仅 `timeline_probe_enabled` 的编译期常量不同。cache key 明确包含 probe 存在性、开关和 N。保留 `has_aux_tensors=False`。不设置全局 PYTHONPATH，不改原包。

安装版 `cute.arch.globaltimer()` 读 `%globaltimer`，单位 ns；它不是 SM cycle counter。每次采样是一条 lane 写全局内存，没有新增 barrier/fence/printf。源码没有改变原 MMA、TMA、TMEM copy 与握手。**仍需检查最终 SASS 指令顺序，不能凭源码证明编译器未移动时间读数。**

活跃基线是 broadcast B1 H40 D128、dense/noncausal、external MX、SM103、双 Q、实际 persistent grid148。小精度 shape127 的 q_stage=1 允许调用，但 N<48 不产生时间戳。目标 CTA0，仅 logical work `(m=0,head=0,batch=0)`，避免其余 persistent tile 覆盖。MMA tid384，softmax tid0/128，correction tid256；只代表这些采样 lane/warp。

每个角色采两个16步窗口：j8–23与j(N−24)–(N−9)。N=ceil(S/128)，S8193的N65足够验证两个完整窗口。MMA每行j提交PV(j)，随后提交QK(j+1)；softmax/correction行j对应S(j)。时间戳不能把异步MMA提交跨度称为实际计算时间，也不能将不同角色重叠等待相加为整核开销。完整槽位在 `PROBE_SCHEMA.md`。

本探针记录 S等待/load-drain/max与stats/exp-pack/P发布/row_sum+empty等待，以及 MMA的V/P+O/K/score-reuse/full等待和scale-copy+提交边界；correction记录stats、scale/ballot、条件体包络、实际执行flag及release。correction flag只代表warp8，不能推断所有correction warp跳过率。

## 远端构建（纯 CPU，已执行）

```bash
python3 /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v1/build_overlay.py --source-package /workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201/lp_fa4/src/lp_fa4 --output /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v1/overlay
```

现有 overlay 已存在，不应重复覆盖。修改构建器后使用新的版本目录。manifest 为 `CPU_PATCH_AST_PASS_RUNTIME_UNTESTED`，绝不等同 GPU 编译成功。

## 独立精度门和导出（主代理已执行 smoke_v1）

以下覆盖H40的127/129/257/8193。相同量化输入比较off/on逐位相等，再与原BF16输入FP32参考比较，阈值沿原LP smoke cosine>0.98、SQNR>8dB，保存实际误差。前三shape探针必须全零；8193两个窗口必须完整、事件顺序正确，flag为0/1。

```bash
/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201/.venv-cu13/bin/python /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v1/run_probe.py --run --mode smoke --export --out-dir /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v1/smoke_v1
```

`--export` 在本进程设 `CUTE_DSL_KEEP=ptx,cubin` 与新目录 DUMP_DIR，同时从唯一新增 forward cache 项调用 `compiled.export_to_c(object_file_path=...,function_name="lp_forward")` 导出 .o。on/off共8份.o及源/包/参数SHA已得到。实际没有生成预期的PTX dump；通过解析.o内唯一CUDA ELF取得真实cubin并离线反汇编SASS，`cuobjdump --dump-ptx`为空，当前不宣称有PTX证据。此独立门包含额外导出环境，不冒充原baseline精度门。

## H40两shape采样（主代理已启动 ABBA，以下为入口示例）

主核预热10次，正式1次；初始化、量化、JIT、输出有限性检查、buffer归零均在 capture 以外。保存最后一次launch的buffer。若增加samples，所有launch同一窗口会覆盖，故不能称每次launch均有独立流水。需要完整逐次观测时分别启动进程。

```bash
/usr/local/bin/nsys profile --trace=cuda --sample=none --cpuctxsw=none --capture-range=cudaProfilerApi --capture-range-end=stop --force-overwrite=false -o /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v1/trace_170100_probe_v1 /workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201/.venv-cu13/bin/python /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v1/run_probe.py --run --mode capture --sequence 170100 --variant probe --samples 1 --export --accuracy-gate /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v1/smoke_v1/result.json --out-dir /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v1/capture_170100_probe_v1

/usr/local/bin/nsys profile --trace=cuda --sample=none --cpuctxsw=none --capture-range=cudaProfilerApi --capture-range-end=stop --force-overwrite=false -o /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v1/trace_510300_probe_v1 /workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201/.venv-cu13/bin/python /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v1/run_probe.py --run --mode capture --sequence 510300 --variant probe --samples 1 --export --accuracy-gate /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v1/smoke_v1/result.json --out-dir /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v1/capture_510300_probe_v1
```

运行应复用外层idle-resident监控；本driver不声明独占、不改频率/boost、不暂停外部任务。以上是裸入口，外层仍需保存 foreign activity、配置及主核执行窗信息。**禁止对globaltimer探针运行NCU**，普通计数器沿用未插桩基线。

off/probe扰动用同shape、同buffer ABI、同环境分别 `--variant off/probe`，按off/on/on/off采主核NSYS时延，输出到四个新目录；以实测差异报告扰动。对导出.o/KEEP cubin做cuobjdump资源、SASS检查：寄存器、静态SMEM、spill、block/grid与原未插桩主核对照，off可能不同于原baseline，未经逐函数比较不得声称相等。on须看到globaltimer读和目标STG，并核对相对原wait/arrive/提交的位置。

## 解码

```bash
python3 /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v1/decode_probe.py /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v1/capture_170100_probe_v1/probe.json --output /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v1/decode_170100_probe_v1
```

输出原始整数ns CSV和validation.json。只有取得实际记录、独立精度门、资源/顺序审查与扰动结果后，才画数据驱动的流水图；未采到的MMA执行时间保持未知。
