"""Whole-kernel counter interpretation, separate from independent theory."""
from pathlib import Path
import csv,hashlib,json,re
P=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
runs=json.loads((P/'whole_kernel_recovery_runs.json').read_text());assert len(runs)==6
metrics=json.loads((P/'whole_kernel_diagnostic_plan.json').read_text())['metrics']
results=[]
for run in runs:
    prefix=P/run['key']
    assert sha(prefix.with_suffix('.ncu-rep').read_bytes())==run['report_sha256']
    assert sha(prefix.with_suffix('.csv').read_bytes())==run['csv_sha256']
    data=list(csv.reader(prefix.with_suffix('.csv').open(newline='')))
    hi=next(i for i,row in enumerate(data) if 'smsp__warps_eligible.avg.per_cycle_active' in row)
    headers=data[hi];units=dict(zip(headers,data[hi+1]))
    entries=[dict(zip(headers,x)) for x in data[hi+2:] if len(x)==len(headers) and x[0].isdigit()]
    assert len(entries)==1
    vals={m:float(entries[0][m].replace(',','')) for m in metrics}
    ts=[json.loads(s) for s in prefix.with_suffix('.telemetry.jsonl').read_text().splitlines()]
    assert ts and not any(t['foreign'] for t in ts)
    lines=[s for s in prefix.with_suffix('.log').read_text().splitlines() if s.startswith('==PROF== Profiling ')]
    assert len(lines)==1
    results.append(dict(h=run['h'],q=run['q'],sweep=run['sweep'],metrics=vals,units=units,
                        profiling=lines[0],exact_native_modules=run['exact_native_modules'],
                        issue_active=vals['smsp__issue_active.avg.per_cycle_active'],
                        active_warps=vals['smsp__warps_active.avg.per_cycle_active'],
                        eligible_warps=vals['smsp__warps_eligible.avg.per_cycle_active'],
                        active_cycle_SM_spread=(vals['sm__cycles_active.max']-vals['sm__cycles_active.min'])/vals['sm__cycles_active.max']))
out=dict(status='Whole-kernel hardware counters recovered with exact native module checks',rows=results,
    SourceCounters=False,globaltimer=False,source_instrumentation_requested=False,full_FA_timing_used_to_fit_theory=False,
    limits=['Eligible warp count is an average; it does not directly give the fraction of cycles with zero eligible warps.',
            'Warp eligibility does not name the producer causing a dependency wait.',
            'Counter replay and uncontrolled clocks mean these are diagnostics, not clean performance measurements.',
            'Module bytes match native code; low-level counter collection may still perturb timing.',
            'No theoretical latency parameter is inferred from complete FA timing.'])
(P/'whole_kernel_recovery_summary.json').write_text(json.dumps(out,indent=2)+'\n')
table='\n'.join(f"|{r['h']},{r['q']}|{r['sweep']}|{r['active_warps']:.3f}|{r['eligible_warps']:.3f}|{r['issue_active']*100:.2f}%|{r['metrics']['sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed']:.2f}%|{r['metrics']['dram__throughput.avg.pct_of_peak_sustained_elapsed']:.3f}%|{r['metrics']['lts__t_sector_hit_rate.pct']:.2f}%|{100*r['active_cycle_SM_spread']:.3f}%|" for r in results)
doc=f'''# 全 kernel：活跃 warp 与可发射 warp

首次采集失败记录保留。根据同项目此前相同失败的恢复证据，本次仅取消profiler进程的CUDA_DISABLE_PTX_JIT设置；原始kernel、指标、shape、10次预热及频率/缓存设置不变。六次采集成功，逐报告核对了原生代码的完整指令字，包括控制位。这个恢复支持环境设置与失败有关，但未证明profiler内部原因。

没有请求SourceCounters、源码插桩或globaltimer。每shape正反序各一次，只用于诊断，正式性能仍采用独立NSYS主kernel结果。

|H,S|轮次|活跃warp/SMSP|可发射warp/SMSP|发射活跃周期|TC活跃周期|DRAM吞吐/峰值|L2命中率|SM活跃周期极差|
|---|---|---:|---:|---:|---:|---:|---:|---:|
{table}

“活跃warp”包含暂时因依赖而无法发射的warp；“可发射warp”才表示具备发射条件。平均可发射数量不能直接换算成无可发射warp的周期比例，也不能仅凭它确定是哪一个生产者或哪条同步造成等待。

TC活跃百分比不是有效FP8 FLOPS利用率。DRAM低吞吐不排除片上缓存、TMA或shared路径的延迟。SM活跃周期极差衡量粗粒度分布，不能排除某个时刻的阶段不均衡。

本结果用于筛选全kernel候选原因；未向理论模型加入从FA时延反推的常数。
'''
(P/'WHOLE_KERNEL_ELIGIBILITY.md').write_text(doc,encoding='utf-8',newline='\n')
print(table)
print('WHOLE_KERNEL_COUNTER_SUMMARY_WRITTEN')
