#!/usr/bin/env python3
"""Infer TMEM model latency from independent probes, never full-FA timing.

Inference is conditional on the decoded SASS controls and primitive latencies.
Reject a one-latency model if it cannot explain the multi-load control.
"""
import json,re
from pathlib import Path
from dependency_model import get_path,serial_loop,two_groups
root=Path(__file__).resolve().parent
audit=json.loads((root/'tmem_sass_audit.json').read_text())['kernels']
sections=(root/'tmem_microbench.sass').read_text().split('Function : ')[1:]
paths={}
for b in sections:
 mode=int(re.search(r'tmem_chainILi(\d)',b)[1]);path=root/f'tmem_mode{mode}.sass';path.write_text(b)
 row=next(r for r in audit if r['mode']==mode);a,z=map(lambda x:int(x,16),row['loop_range'])
 paths[mode]=get_path(path,[(a,z+16)])
params=dict(ex2=14.0,shfl=26.0,mbarrier_ready=61.0,r2ur=13.0,ldred32=0.0,load32=0.0,load64=0.0,lds=0.0,named_barrier=40.0)
fits=[]
for mode,key,measured in [(3,'ldred32',82),(4,'load32',120),(2,'load64',168)]:
 candidates=[]
 for latency in range(81):
  p=dict(params);p[key]=latency
  predicted=serial_loop(paths[mode],p)['period']
  if abs(predicted-measured)<.01:candidates.append(latency)
 fits.append(dict(mode=mode,parameter=key,independent_measured_slope=measured,compatible_latencies=candidates))
 if len(candidates)==1:params[key]=candidates[0]
validation=[dict(mode=m,predicted=serial_loop(paths[m],params)['period'],measured=s) for m,s in [(0,103),(1,160)]]
interval_fits=[]
for mode,key,measured in [(0,'tmem_interval_red32',103),(1,'tmem_interval_plain32',160)]:
 candidates=[]
 for interval in range(1,65):
  p=dict(params);p[key]=interval
  predicted=serial_loop(paths[mode],p)['period']
  if abs(predicted-measured)<.01:candidates.append(interval)
 interval_fits.append(dict(mode=mode,parameter=key,compatible_intervals=candidates))
result=dict(assumptions=params,inferred=fits,held_out_independent_controls=validation,interval_candidates=interval_fits,
 note='All measurements here are independent TMEM probes. No FA elapsed cycles are read. Agreement does not validate a full-GPU model.')
(root/'tmem_parameter_inference.json').write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2))
