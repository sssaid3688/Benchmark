"""Analyze finite diagnostic results; never modify the theoretical model."""
from pathlib import Path
import hashlib,json,statistics
P=Path(__file__).resolve().parent
done=json.loads((P/'loader_register_completion.json').read_text())
assert done['status']=='complete'
rows=json.loads((P/'loader_register_performance.json').read_text())
gold=json.loads((P/'loader_register_correctness.json').read_text())
plan=json.loads((P/'loader_register_run_plan.json').read_text())
assert len(rows)==24 and len(gold)==21 and all(r['pass_golden'] for r in gold)
summary=[]
for h,q in plan['performance_shapes']:
    group={}
    for arm in plan['arms']:
        rs=[r for r in rows if (r['h'],r['q'],r['arm'])==(h,q,arm)]
        assert len(rs)==2
        samples=[v for r in rs for v in r['ms']];assert len(samples)==20
        telemetry=[]
        for r in rs:
            assert hashlib.sha256((P/(r['trace']+'.sqlite')).read_bytes()).hexdigest()==r['sqlite_sha256']
            ts=[json.loads(line) for line in (P/(r['trace']+'.telemetry.jsonl')).read_text().splitlines()]
            assert not any(t['foreign'] for t in ts)
            telemetry.extend(ts)
        active=[t for t in telemetry if int(t['gpu'].split(',')[0])>20]
        clocks=[float(t['gpu'].split(',')[1]) for t in active]
        group[arm]=dict(samples=20,min_ms=min(samples),median_ms=statistics.median(samples),max_ms=max(samples),
                        sweep_min_ms=[min(r['ms']) for r in rs],sweep_median_ms=[statistics.median(r['ms']) for r in rs],
                        tflops=4*h*q*q*128/min(samples)/1e9,
                        sampled_active_sm_clock_range=[min(clocks),max(clocks)] if clocks else None,
                        sampled_active_gpu_observations=len(active))
    baseline=group['r32']
    for arm,r in group.items():
        r['best_speedup_percent']=100*(baseline['min_ms']/r['min_ms']-1)
        r['median_speedup_percent']=100*(baseline['median_ms']/r['median_ms']-1)
        r['per_sweep_best_speedup_percent']=[100*(a/b-1) for a,b in zip(baseline['sweep_min_ms'],r['sweep_min_ms'])]
    summary.append(dict(h=h,q=q,arms=group))
result=dict(status='Completed whole-kernel diagnostic, not theoretical-cycle calibration',golden_runs=21,
            golden_lengths=[127,129,8192,8193,16385],q8193_repetitions=3,performance_runs=24,kernel_samples=240,
            all_output_digests_match=True,results=summary,
            controls='A original32; B compiled Load48; C B with103 non-Load control words restored to A',
            limitations=plan['limitations']+['Only20best-sample comparisons; no confidence interval or strict clock locking.',
             'Telemetry clocks are not synchronized to individual kernels and cannot normalize their timings.',
             'All arms keep LD.RED; this is separate from the completed LD.RED ablation.'],
            theory_parameters_changed=False,actual_bottleneck_proved=False)
(P/'loader_register_summary.json').write_text(json.dumps(result,indent=2)+'\n')
table='\n'.join(f"|1,{r['h']},{r['q']},128|{r['arms']['r32']['min_ms']:.6f}|{r['arms']['r48']['min_ms']:.6f}|{r['arms']['r48_sched32']['min_ms']:.6f}|{r['arms']['r48']['best_speedup_percent']:+.3f}%|{r['arms']['r48_sched32']['best_speedup_percent']:+.3f}%|" for r in summary)
sweeps='\n'.join(f"|{r['h']},{r['q']}|{arm}|{a['per_sweep_best_speedup_percent'][0]:+.3f}%|{a['per_sweep_best_speedup_percent'][1]:+.3f}%|{a['median_speedup_percent']:+.3f}%|{a['sampled_active_sm_clock_range']}|" for r in summary for arm,a in r['arms'].items() if arm!='r32')
doc=f'''# 搬运寄存器与全 kernel 性能对照

本实验从整个 kernel 的搬运供给和寄存器配置入手，检查历史记录中70,777,280次局部内存请求是否代表主要性能限制。计数本身不等于耗时。

## 三个对照

- A：Load预算32，重编译后原生ResidualMask的全部机器指令与原版一致。
- B：仅在源码Load分支将预算增至48。MMA、softmax、correction、epilogue预算不变。Load的8个LDL与8个STL静态位置消失，其中主体每4KV的8读2写消失；栈从88减至24字节。CTA寄存器分配与shared用量保持相同。
- C：B的诊断版本，将其他分支变化的103个指令控制字恢复为A的值，保留B的Load代码与地址重定位。所有其余二进制字节与B相同。C只用于诊断；没有部署到生产代码。

最初严格静态检查发现非Load控制位也变化并停止；随后才建立C对照，没有把这类变化藏掉。源码单因素变化不等于只删除spill；Load内的分配与调度同时变化，不能把A/B结果解释为纯局部内存延迟。

## 精度和主 kernel 时延

共21次golden测试通过：H16，长度127、129、8192、8193、16385，其中8193重复三次。三个版本的O/LSE摘要一致。以下四个性能shape也全部摘要一致；超长shape未做完整golden。

每轮预热10次、正式10次，A/B/C后反序C/B/A，每版本每shape20个样本，取最优。NSYS记录GPU主kernel的start/end，计时不含CPU启动、等待、其他kernel。全部性能shape走ResidualMask，C的改动实际生效。所有版本仍使用LD.RED。

|Shape B,H,S,D|A：32 ms|B：48 ms|C：48+原调度 ms|B相对A加速|C相对A加速|
|---|---:|---:|---:|---:|---:|
{table}

为避免只看最优值，保留每轮和中位数变化：

|H,S|版本|正序最优加速|反序最优加速|合并中位数加速|活跃时采样SM频率 MHz|
|---|---|---:|---:|---:|---|
{sweeps}

频率没有锁定，采样频率不能精确匹配某次kernel，不据此修正时延；这不是置信区间。小幅差异需结合正反轮次判断，不应把每个正值都宣称为稳定优化。

## 与理论模型的关系

该实验用于排查整核限制，不用完整FA时间反推硬件延迟。现有786 cycles/KV条件下界未更改；实际最大瓶颈仍未证明。原始计划、失败的严格静态检查、二进制、SASS、全部时延与监控记录一起保留。
'''
(P/'LOADER_REGISTER_CONTROL.md').write_text(doc,encoding='utf-8',newline='\n')
print(table)
print('LOADER_SUMMARY_WRITTEN; theory unchanged')
