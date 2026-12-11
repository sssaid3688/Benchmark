# LP softmax0 轻量流水探针 v2

独立目录/源码副本/driver/gate，v1证据保留。2026-12-02主代理已完成GPU smoke四shape全部PASS、off/on逐位等价，以及两个H40 shape的ABBA采样。实际机器码无新增LDL/STL、STACK仍为0，静态指令+3.95%；最佳观测时延比变化约+1.897%/+0.451%。两shape的真实early/late图已保存在 `figures/index.html`（独立内嵌SVG）及四张PNG/SVG。详细数据和边界见 `ACTUAL_RESULTS.md`。

v1实际增加约25%–28%时延，静态代码+35.77%、STACK0→16并新增LDL/STL。v2仅采softmax0 tid0、CTA0、work m0/head0/batch0，5个边界：S等待前、等待后、P发布、row_sum完成/empty等待前、empty等待后。每个step只计算一次选择条件和buffer索引，其余MMA/correction角色无采样调用。early j8–15、late j(N−16)–(N−9)，每窗8步，总共80个int64=640B。

继续使用v1已经实际GPU通过的cute.arch.globaltimer与tensor store API，不增加源码barrier/fence/printf。不提前承诺无spill或零扰动；需要实际机器码与NSYS验证。两个softmax角色的控制流可能仍共享，非selected CTA也可能执行索引/条件开销。

CPU构建已完成：`overlay/manifest.json`。主代理GPU smoke入口：

```bash
/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201/.venv-cu13/bin/python /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v2/run_probe.py --run --mode smoke --export --out-dir /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_probe_cpu_v2/smoke_v1
```

off/on均传相同80-word buffer，仅编译期开关不同，独立cache key。四精度shape H40 127/129/257/8193；输出逐位等价+原输入FP32参考+记录完整性。小shape N<32无记录，8193两个窗口必全。

通过新gate后，沿用v1外层NSYS/idle-resident wrapper，调用本目录run_probe.py，`--mode capture --sequence 170100或510300 --variant off或probe --samples 1 --export --accuracy-gate <本目录smoke_v1/result.json> --out-dir <新目录>`。预热固定10次，capture外归零/有限性检查。先对每个shape做off/on/on/off；只解释其自身扰动通过后的数据。不得复用v1gate，不在globaltimer变体上运行NCU。

实际源码SHA在manifest。构建器使用冻结的v1参数链快照，删除全部30处v1采样后，仅在softmax_step加5处v2采样。选中索引计算一次后传递给5处，避免v1反复6角色×2窗口筛选。若此版仍明显扰动，下一步可进一步缩成单个wait两点，或独立审查有副作用的predicate inline PTX；不把未经编译的候选当成低扰动方案。
