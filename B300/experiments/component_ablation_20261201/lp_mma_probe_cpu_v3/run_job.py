"""Finite observed-idle-gap launcher, no external process or clock control."""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from run_worker import ARMS,HERE,REPO,sha,save
from resident_gap import monitored

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run',action='store_true')
    ap.add_argument('--arm',choices=ARMS,required=True);ap.add_argument('--mode',choices=['smoke','capture'],required=True)
    ap.add_argument('--sequence',type=int,choices=[127,8065,8193,170100,510300],required=True)
    ap.add_argument('--variant',choices=['off','probe'],default='probe');ap.add_argument('--out-dir',type=Path,required=True)
    ap.add_argument('--gate',type=Path);ap.add_argument('--gap-timeout',type=int,default=120)
    a=ap.parse_args()
    cmd=[str(REPO/'.venv-cu13/bin/python'),'-u',str(HERE/'run_worker.py'),'--run','--arm',a.arm,'--mode',a.mode,
         '--sequence',str(a.sequence),'--variant',a.variant,'--out-dir',str(a.out_dir/'worker')]
    if a.gate:cmd+=['--gate',str(a.gate)]
    prefix=a.out_dir/'profile/capture'
    if a.mode=='capture':cmd=['/usr/local/bin/nsys','profile','--trace=cuda','--sample=none','--cpuctxsw=none',
                             '--capture-range=cudaProfilerApi','--capture-range-end=stop','--force-overwrite=false','-o',str(prefix)]+cmd
    if not a.run:print(json.dumps(cmd));return
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    env=dict(os.environ)
    for key in ('PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT'):env.pop(key,None)
    log,obs=monitored(cmd,a.out_dir/'profile',env,a.gap_timeout,900)
    worker=json.loads((a.out_dir/'worker/result.json').read_text());assert worker['status']=='PASS'
    rec=dict(status='PASS',arm=a.arm,mode=a.mode,sequence=a.sequence,variant=a.variant,
             observation=obs,eligible=obs['labels']==['NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES'] and len(obs['configured_clock_power'])==1,
             worker_sha256=sha(a.out_dir/'worker/result.json'),launcher_sha256=sha(__file__),log_sha256=sha(log))
    if a.mode=='capture':
        db=prefix.with_suffix('.sqlite')
        with (a.out_dir/'export.log').open('w') as stream:
            subprocess.run(['/usr/local/bin/nsys','export','--type=sqlite','--output',str(db),str(prefix.with_suffix('.nsys-rep'))],check=True,stdout=stream,stderr=subprocess.STDOUT)
        with sqlite3.connect(f'file:{db.as_posix()}?mode=ro',uri=True) as con:
            names=dict(con.execute('select id,value from StringIds'))
            rows=con.execute('select start,end,demangledName,gridX,gridY,gridZ,blockX,blockY,blockZ,staticSharedMemory,dynamicSharedMemory from CUPTI_ACTIVITY_KIND_KERNEL order by start').fetchall()
        assert len(rows)==2 and all('FlashAttentionForwardSm100' in names[r[2]] and tuple(r[3:])==(148,1,1,512,1,1,0,190464) for r in rows)
        rec.update(samples_ms=[(r[1]-r[0])/1e6 for r in rows],kernel_records=rows,sqlite_sha256=sha(db),
                   probe_sha256=sha(a.out_dir/'worker/probe.json'),probe_last_launch_index=1)
        rec['observed_best_ms']=min(rec['samples_ms'])
    save(a.out_dir/'result.json',rec)
    print(json.dumps({k:rec[k] for k in ('status','arm','mode','sequence','variant','eligible')}),flush=True)

if __name__=='__main__':main()
