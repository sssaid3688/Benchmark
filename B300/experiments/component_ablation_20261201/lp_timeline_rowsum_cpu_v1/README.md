# v2 探针的 row_sum keep/freeze 对照

CPU准备目录，GPU仅由主任务启动。原`lp_timeline_probe_cpu_v2`源码、driver、gate及已测证据完全保留。本目录独立gate，默认命令只打印计划；`--run`才执行GPU。

目标是比较相同探针边界上的`R=t3−t2`（sum程序）、`W=t4−t3`（stats-empty等待）、`T=R+W`，判断本地被去掉的sum计算是否被等待补上。探针没有记录另一softmax/correction/MMA实际完成事件，不能凭W变化把瓶颈唯一归因到某个角色。

## 严格匹配的四臂

| arm | timer | steady row_sum | 用途 |
|---|---|---|---|
| off_keep | 关闭 | 原始 | 对照原始kernel |
| probe_keep | v2五边界 | 原始 | 原流程局部跨度 |
| probe_freeze | 同v2五边界 | 66条NOP | 冻结sum后的局部跨度 |
| off_freeze | 关闭 | 同66条NOP | 独立测freeze的探针扰动 |

freeze只用现有export机器码替换64条FADD2、1条FMUL、1条FADD，保留所有调度控制字段、地址、branch、barrier、TMEM、scale、P和O字节。保留每个logical work的first-KV sum，最终归一化故意改变。freeze不能标为正确FA，不能复用普通FA精度gate。两个softmax角色共用steady代码，因此两边的sum均冻结；只测softmax0的探针不构成对另一角色的固定控制。

NOP保留原slot/stall，是固定编译排程的功能算术消融，不能等同重编译完全删除sum。只有在实际DFA审计、反汇编和独立smoke通过后才能运行比较。

## 独立验证

`prepare_artifacts.py --write`只做CPU工作：从已经由主任务运行的v2实际AOT取S8193/170100/510300两variant，绑定完整函数SHA，调用新DFA审计，生成12份keep/freeze cubin及host对象，重新反汇编，校验exact66、非目标字节、资源和全部控制字段。

`run_rowsum_probe.py --mode smoke`用S8193实际编译的当前参数host，要求其完整native cubin等于归档artifact，再将唯一payload换入并加载。同shape keep要求与原调用逐位一致并通过BF16/FP32参考；freeze要求有限值/重复逐位一致；四臂均校验probe结构，另外keep和freeze各自要求off/probe输出逐位一致。该新gate绑定driver/manifest/overlay/decoder/helper/package/input身份。

长shape capture每次仍导出当前参数host并要求完整native cubin匹配该shape artifact，避免误用8193窗口常量。保持warmup10，正式默认2次，NSYS只收cudaProfilerApi区域的主kernelGPU时长。probe buffer只留下最后一次launch，所以图与最佳kernel不保证同一launch。使用含globaltimer的kernel时禁止NCU，不宣称有NCU提供的实际loaded SASS身份；证据是唯一完整payload替换、模块加载与独立运行门。

监控复用现有idle-resident采样，启动前有限等待空档，不锁钟、不改boost、不暂停外部任务。原始标签和query缺口均保留，监控范围是整个profile进程而非精确kernel边界，不称独占或全局最优。

## 完整命令

下面命令由主任务在远端执行；准备阶段本子任务只执行CPU检查。

```bash
python3 /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_rowsum_cpu_v1/prepare_artifacts.py --write

python3 /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_rowsum_cpu_v1/run_rowsum_probe.py --check-only --out-dir /tmp/lp_rowsum_check_unused

python3 /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_rowsum_cpu_v1/run_batch.py --run --mode smoke --out-dir /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_rowsum_cpu_v1/smoke_v1

python3 /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_rowsum_cpu_v1/run_batch.py --run --mode capture --sequence 170100 --order off_keep probe_keep probe_freeze off_freeze --out-dir /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_rowsum_s170100_v1

python3 /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_rowsum_cpu_v1/run_batch.py --run --mode capture --sequence 510300 --order off_keep probe_keep probe_freeze off_freeze --out-dir /workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201/lp_timeline_rowsum_s510300_v1
```

`--order probe_freeze`可以只跑一个短批；各out-dir必须新建且不覆盖旧证据。默认完整次序包含四臂及反序，主任务可按空档拆分，不要求整组独占。未来结果应同时报告两shape的early/late R/W/T、每arm原始监控标签、每sum模式自身off/probe扰动与全部samples。
