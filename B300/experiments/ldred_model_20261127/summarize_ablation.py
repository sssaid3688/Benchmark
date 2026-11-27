#!/usr/bin/env python3
"""Produce only measured results; refuses to call an incomplete matrix complete."""
import argparse
import csv
import json
from pathlib import Path
import statistics

def summarize(root):
    data=json.loads((root/'performance.json').read_text())
    groups={}
    for d in data:groups.setdefault((d['h'],d['q']),{}).setdefault(d['arm'],[]).append(d)
    rows=[]
    for (h,q),arms in sorted(groups.items()):
        if set(arms)!= {'ldred32','load32_max','load64_max'}:continue
        if any({r['sweep'] for r in v}!={0,1} for v in arms.values()):continue
        summary={}
        for arm,runs in arms.items():
            samples=[x for r in runs for x in r['ms']]
            assert len(samples)==20,(h,q,arm,len(samples))
            assert len({tuple(r['attributes']) for r in runs})==1
            best=min(samples)
            summary[arm]={'samples':len(samples),'best_ms':best,'median_ms':statistics.median(samples),
                          'min_ms_by_sweep':[min(r['ms']) for r in sorted(runs,key=lambda r:r['sweep'])],
                          'tflops':4*h*q*q*128/best/1e9}
        assert len({tuple(v[0]['attributes']) for v in arms.values()})==1
        a,b,c=(summary[x] for x in ['ldred32','load32_max','load64_max'])
        rows.append({'h':h,'q':q,'ldred_best_ms':a['best_ms'],'load32_best_ms':b['best_ms'],
          'load64_best_ms':c['best_ms'],'ldred_tflops':a['tflops'],'load32_tflops':b['tflops'],
          'load64_tflops':c['tflops'],'ldred_speedup_pct':100*(b['best_ms']/a['best_ms']-1),
          'ldred_latency_reduction_pct':100*(1-a['best_ms']/b['best_ms']),
          'vs_load64_speedup_pct':100*(c['best_ms']/a['best_ms']-1),'detail':summary})
    (root/'ablation_summary.json').write_text(json.dumps(rows,indent=2))
    if rows:
        fields=[k for k in rows[0] if k!='detail']
        with (root/'ablation_summary.csv').open('w',newline='') as f:
            w=csv.DictWriter(f,fields,extrasaction='ignore');w.writeheader();w.writerows(rows)
    complete={(r['h'],r['q']) for r in rows}=={(16,8192),(16,16384),(16,170100),(16,510300),(40,170100),(40,510300)}
    print(json.dumps({'complete':complete,'rows':rows},indent=2))
    return complete

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('directory',nargs='?',default=str(Path(__file__).parent));a=p.parse_args()
    summarize(Path(a.directory))
