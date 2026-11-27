#!/usr/bin/env python3
"""Adjudicate old NVML '[No data]' false positives using prior owned PID evidence.

Never accepts an unknown/foreign PID. Keeps the first complete valid attempt
for a missing planned run, not the fastest attempt. Existing runs stay fixed.
"""
import json
from pathlib import Path
import re
import statistics
from run_ablation import OUT,BIN,kernel_times

file=OUT/'performance.json'
rows=json.loads(file.read_text())
have={(r['h'],r['q'],r['sweep'],r['arm']) for r in rows}
audit=[]
files=sorted(OUT.glob('perf_*.telemetry.jsonl'),key=lambda p:(p.name.rsplit('_try',1)[0],int(p.name.rsplit('_try',1)[1].split('.')[0])))
for f in files:
    m=re.fullmatch(r'perf_h(\d+)_q(\d+)_sweep(\d+)_(ldred32|load32_max|load64_max)_try(\d+)\.telemetry\.jsonl',f.name)
    if not m:continue
    h,q,sweep=map(int,m.group(1,2,3));arm=m[4]
    if (h,q,sweep,arm) in have:continue
    own=set();ghosts=[];valid=True
    samples=[json.loads(l) for l in f.read_text().splitlines()]
    for s in samples:
        for app in s['apps']:
            pid,name=app.split(',',1);pid=int(pid);name=name.strip()
            if name==str(BIN/('b300_fa_'+arm)):own.add(pid)
            elif pid in own and name=='[No data]':ghosts.append({'time':s['time'],'pid':pid})
            else:valid=False
    prefix=Path(str(f).removesuffix('.telemetry.jsonl'))
    if not valid or not ghosts or not prefix.with_suffix('.sqlite').exists():continue
    log=prefix.with_suffix('.log').read_text()
    if 'Generated:' not in log:continue
    try:times,attrs,kernel=kernel_times(prefix.with_suffix('.sqlite'),10)
    except Exception:continue
    row={'h':h,'q':q,'arm':arm,'sweep':sweep,'ms':times,'best_ms':min(times),
         'median_ms':statistics.median(times),'best_tflops':4*h*q*q*128/min(times)/1e9,
         'attributes':attrs,'kernel':kernel,'trace':str(prefix),
         'adjudication':'complete trace; only false-positive foreign entries were previously observed owned PIDs at teardown'}
    rows.append(row);have.add((h,q,sweep,arm))
    audit.append({'trace':str(prefix),'owned_pids':sorted(own),'teardown_observations':ghosts,
                  'main_kernel_count':20,'measured_samples':10,'chosen_attempt':int(m[5])})
(OUT/'teardown_recovery_audit.json').write_text(json.dumps(audit,indent=2))
file.write_text(json.dumps(rows,indent=2))
print(json.dumps(audit,indent=2))
