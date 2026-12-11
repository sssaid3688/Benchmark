"""Finite sequential schedule; root launches only one suite at a time."""
import argparse,json,subprocess
from pathlib import Path
H=Path(__file__).resolve().parent;PY='/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201/.venv-cu13/bin/python'
p=argparse.ArgumentParser();p.add_argument('--run',action='store_true');p.add_argument('--phase',choices=['smoke','identity','perf','counters'],required=True);a=p.parse_args()
if a.phase=='smoke':
    cases=[(arm,pol,8193,0,f'smoke_{arm}_{pol}_8193_v1') for pol in ('skip','execute') for arm in ('control','score_mov')]
    cases += [(arm,'native',q,13,f'smoke_{arm}_native_{q}_seed13_v1') for q in (127,257,8065) for arm in ('control','score_mov')]
elif a.phase=='identity':cases=[(arm,pol,8193,0,f'identity_{arm}_{pol}_v1') for pol in ('skip','execute') for arm in ('control','score_mov')]
else:cases=[(arm,pol,q,0,f'{a.phase}_{arm}_{pol}_{q}_v1') for q in (170100,510300) for pol in ('skip','execute') for arm in ('control','score_mov')]
if not a.run:print(json.dumps(cases));raise SystemExit
assert not (H/(a.phase+'_suite.json')).exists()
results=[]
for arm,pol,q,seed,name in cases:
    assert not (H/name).exists()
    cmd=[PY,str(H/'run.py'),'--run','--phase',a.phase,'--arm',arm,'--policy',pol,'--sequence',str(q),'--seed',str(seed),'--out-dir',str(H/name)]
    subprocess.run(cmd,check=True)
    r=json.loads((H/name/'result.json').read_text());results.append(dict(directory=name,status=r['status'],eligible=r['eligible'],samples_ms=r.get('samples_ms')))
    (H/(a.phase+'_suite_progress.json')).write_text(json.dumps(results,indent=2)+'\n')
(H/(a.phase+'_suite.json')).write_text(json.dumps(dict(status='COMPLETE',phase=a.phase,runs=results),indent=2)+'\n')
