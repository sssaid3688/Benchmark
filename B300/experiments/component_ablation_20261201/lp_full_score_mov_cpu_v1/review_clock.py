"""Classify only current capture-envelope samples, never historical timings."""
from collections import Counter
from datetime import datetime,timezone,timedelta
import json
from pathlib import Path
from prepare import H,sha,save
d=H/'clock_reason_observation_v1';spec=json.loads((d/'observation.json').read_text())
assert spec['status']=='COMPLETE_READ_ONLY_OBSERVATION' and sha(d/'samples.jsonl')==spec['raw_jsonl_sha256']
raw=[json.loads(x) for x in (d/'samples.jsonl').read_text().splitlines()];groups={};excluded=0
for r in raw:
    candidates=[x for x in r['counter_tasks'] if x.get('status')=='RUNNING_OWN_CAPTURE' and x.get('worker',{}).get('status')=='CAPTURE_PENDING']
    assert len(candidates)<=1
    if not candidates or 'gpu' not in r:excluded+=1;continue
    x=candidates[0];case=Path(x['path']).parent.parent.name;groups.setdefault(case,[]).append(r)
rows=[]
for case,xs in sorted(groups.items()):
    gpu=[x['gpu'] for x in xs];ranges={}
    for key in ('utilization.gpu','clocks.current.sm','clocks.current.memory','power.draw','temperature.gpu'):
        vals=[float(x[key]) for x in gpu];ranges[key]=[min(vals),max(vals)]
    configs=sorted({tuple(x[k] for k in ('clocks.applications.graphics','clocks.applications.memory','power.limit','enforced.power.limit')) for x in gpu})
    reasons={k:dict(Counter(x[k] for x in gpu)) for k in gpu[0] if k.startswith('clocks_event_reasons.')}
    rows.append(dict(case=case,samples=len(xs),sample_indices=[x['index'] for x in xs],ranges=ranges,configs=configs,reasons=reasons))
tz=timezone(timedelta(hours=8));stamp=lambda n:datetime.fromtimestamp(n/1e9,tz).isoformat()
out=dict(status='PASS_CURRENT_CAPTURE_ENVELOPE_CLASSIFICATION',samples=len(raw),excluded_samples=excluded,rows=rows,
    start=stamp(spec['start']['unix_ns']),stop=stamp(spec['stop']['unix_ns']),raw_sha256=sha(d/'samples.jsonl'),reviewer_sha256=sha(__file__),
    caveat='Only current NCU CAPTURE_PENDING profiler/replay envelopes, sampled every 0.5 s. Not exact selected kernel boundaries, not NSYS performance captures, not evidence about preceding runs. No clock/power mutation or extra GPU launch.')
save(d/'classified.json',out)
md=['# 本轮长 shape 的时钟限制观测','',f"只读采样时间：{out['start']} 至 {out['stop']}，共 {len(raw)} 次查询；仅使用同次 counter worker 状态为 CAPTURE_PENDING 且进程记录为 RUNNING_OWN_CAPTURE 的点。其余 {excluded} 点不进入捕获窗口的机制结论。",'',
'| NCU case | 有效点数 | SM MHz 范围 | 功耗 W 范围 | sw_power_cap Active 点数 |', '|---|---:|---|---|---:|']
for r in rows:
    md.append(f"| {r['case']} | {r['samples']} | {r['ranges']['clocks.current.sm']} | {r['ranges']['power.draw']} | {r['reasons']['clocks_event_reasons.sw_power_cap'].get('Active',0)} |")
md+=['','Active 表示 NVIDIA 在该采样点报告软件功耗限制；不能仅由功耗接近上限推断。每个原始限制原因、配置和样本索引均保存在 classified.json，缺失值不会自动当成未限制。','',
'CAPTURE_PENDING 包含 profiler/replay 包络，并非精确单次 kernel 起止。该证据仅解释本轮 NCU 包络内出现的限制事件，不可直接归属于所选 NCU launch，更不能倒推此前 NSYS 最小时延的降频原因或算出其百分比贡献。监控没有修改 clock/power，没有启动 GPU 计算；它开始于 NSYS 性能采集完成之后。','',f"原始 JSONL SHA256：`{out['raw_sha256']}`。",'']
(d/'RESULTS.md').write_text('\n'.join(md),encoding='utf-8')
print(json.dumps(dict(status=out['status'],samples=len(raw),excluded=excluded,cases=[dict(case=r['case'],samples=r['samples'],ranges=r['ranges'],sw_power_cap=r['reasons']['clocks_event_reasons.sw_power_cap']) for r in rows]),indent=2))
