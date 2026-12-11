"""Serial predefined cases; separate smoke and formal phases, no overwrite."""
import argparse,json,subprocess,sys
from pathlib import Path
H=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--phase',choices=['smoke','formal'],required=True);a=p.parse_args()
def case(phase,arm,policy,seq,seed=0):
    name=f'{phase}_{arm}_{policy}_{seq}'+('_seed13' if seed else '')+'_v1'
    if phase=='identity':name=f'identity_{arm}_{policy}_v1'
    d=H/name
    if (d/'result.json').exists():
        r=json.loads((d/'result.json').read_text());assert r['status']=='PASS_ROWMAX_'+phase.upper();print('ALREADY_RECORDED',name,flush=True);return
    assert not d.exists(),f'Incomplete capture retained: {d}'
    subprocess.run([sys.executable,str(H/'run.py'),'--run','--phase',phase,'--arm',arm,'--policy',policy,'--sequence',str(seq),'--seed',str(seed),'--out-dir',name],cwd=H,check=True)
if a.phase=='smoke':
    for arm in ('max_keep','scalar_off','plain_load'):
        for policy in ('native','skip','execute'):case('smoke',arm,policy,8193)
    for arm in ('max_keep','scalar_off','plain_load'):case('smoke',arm,'native',8065,13)
    subprocess.run([sys.executable,str(H/'gate.py')],cwd=H,check=True)
else:
    for arm in ('max_keep','scalar_off','plain_load'):
        for policy in ('skip','execute'):case('identity',arm,policy,8193)
    for seq in (170100,510300):
        for policy in ('skip','execute'):
            for arm in ('max_keep','scalar_off','plain_load'):case('perf',arm,policy,seq)
    for seq in (170100,510300):
        for policy in ('skip','execute'):
            for arm in ('max_keep','scalar_off','plain_load'):case('counters',arm,policy,seq)
print('COMPLETE_'+a.phase.upper()+'_SUITE',flush=True)
