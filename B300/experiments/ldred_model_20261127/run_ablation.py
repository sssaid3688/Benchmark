#!/usr/bin/env python3
"""Correctness and exclusive-GPU, kernel-only LD.RED A/B measurements."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import statistics
import subprocess
import time

ROOT = Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model')
BIN = Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8')
OUT = ROOT / 'B300/experiments/ldred_model_20261127'
ARMS = ['ldred32', 'load32_max', 'load64_max']

def process_identity(pid):
    try:
        # Linux /proc stat: comm may contain spaces or parentheses.
        fields=Path(f'/proc/{pid}/stat').read_text().rsplit(')',1)[1].split()
        return {'parent':int(fields[1]),'group':int(fields[2]),'start_ticks':int(fields[19])}
    except (FileNotFoundError,PermissionError,ProcessLookupError):
        return None

def descendant_of(pid,root):
    for _ in range(64):
        if pid==root:return True
        ident=process_identity(pid)
        if not ident or ident['parent'] in [0,pid]:return False
        pid=ident['parent']
    return False

def gpu_state(owner_group=None, known_owned=None):
    apps = subprocess.check_output(['nvidia-smi','--query-compute-apps=pid,process_name',
                                    '--format=csv,noheader,nounits'],text=True).strip().splitlines()
    foreign=[]
    if known_owned is None:known_owned={}
    for app in apps:
        pid=int(app.split(',',1)[0])
        ident=process_identity(pid)
        if owner_group is not None and ident and (ident['group']==owner_group or descendant_of(pid,owner_group)):
            known_owned[pid]=ident['start_ticks']
        elif pid in known_owned and (ident is None or ident['start_ticks']==known_owned[pid]):
            # NVML may retain a dying PID with process_name="[No data]".
            # Its identity was verified in this run; a recycled PID is not allowed.
            pass
        else:
            foreign.append(app)
    gpu = subprocess.check_output(['nvidia-smi',
        '--query-gpu=utilization.gpu,clocks.sm,clocks.mem,power.draw,temperature.gpu,memory.used',
        '--format=csv,noheader,nounits'],text=True).strip()
    return {'time':time.time(),'foreign':foreign,'gpu':gpu,'apps':apps,
            'owned_process_start_ticks':dict(known_owned)}

def wait_idle():
    start = None
    last_print = 0
    while True:
        state = gpu_state()
        idle = not state['apps'] and int(state['gpu'].split(',')[0]) <= 5
        if idle:
            if start is None: start = time.monotonic()
            if time.monotonic()-start >= 10: return
        else:
            start = None
        if time.monotonic()-last_print > 30:
            print('WAIT_IDLE',json.dumps(state),flush=True)
            last_print = time.monotonic()
        time.sleep(1)

def monitored_run(cmd, prefix, env=None, timeout=600):
    wait_idle()
    with prefix.with_suffix('.log').open('w') as log, prefix.with_suffix('.telemetry.jsonl').open('w') as monitor:
        print('RUN',prefix.name,flush=True)
        log.write('COMMAND '+json.dumps(cmd)+'\n'); log.flush()
        proc = subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,env=env,start_new_session=True)
        known_owned={}
        ident=process_identity(proc.pid)
        if ident:known_owned[proc.pid]=ident['start_ticks']
        t0 = time.monotonic()
        bad = None
        while proc.poll() is None:
            state = gpu_state(proc.pid,known_owned)
            monitor.write(json.dumps(state)+'\n'); monitor.flush()
            if state['foreign']: bad = 'foreign GPU process appeared'
            if time.monotonic()-t0 > timeout: bad = 'timeout'
            if bad:
                os.killpg(proc.pid,signal.SIGTERM)
                try: proc.wait(10)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid,signal.SIGKILL); proc.wait()
                break
            time.sleep(.25)
        if bad:
            print('INVALID',prefix.name,bad,flush=True)
            return False
        if proc.returncode:
            raise RuntimeError(f'{prefix}: return code {proc.returncode}; inspect log')
    return True

def kernel_times(db, iterations):
    con=sqlite3.connect(db)
    rows=con.execute('''SELECT k.start,k.end,s.value,k.gridX,k.gridY,k.gridZ,
                      k.blockX,k.registersPerThread,k.staticSharedMemory,k.dynamicSharedMemory
                      FROM CUPTI_ACTIVITY_KIND_KERNEL k JOIN StringIds s ON s.id=k.demangledName
                      WHERE s.value LIKE '%Sm100FmhaFwdKernelTmaWarpspecialized%'
                      ORDER BY k.start''').fetchall()
    con.close()
    assert len(rows)==10+iterations, (db,len(rows),10+iterations)
    selected=rows[10:]
    return [(r[1]-r[0])/1e6 for r in selected], rows[0][3:], rows[0][2]

def next_attempt(prefix):
    attempt=0
    while prefix.with_name(prefix.name+f'_try{attempt}').with_suffix('.log').exists():attempt+=1
    return attempt

def verify():
    file=OUT/'correctness.json'
    summary=json.loads(file.read_text()) if file.exists() else []
    for q in [127,129,8192,8193,16385]:
        for rep in range(3 if q==8193 else 1):
            if any(r['q']==q and r['rep']==rep and r['pass'] and r['identical_digest'] for r in summary):continue
            digest={}
            for arm in ARMS:
                prefix=OUT / f'verify_q{q}_{rep}_{arm}'
                args=[str(BIN / ('b300_fa_'+arm)), '--b=1','--h=16',f'--q={q}',f'--k={q}',
                      '--d=128','--mask=no','--verify','--warmup_iterations=0','--iterations=1']
                env=dict(os.environ,FA_OUTPUT_DIGEST='1')
                attempt=next_attempt(prefix)
                while not monitored_run(args,prefix.with_name(prefix.name+f'_try{attempt}'),env): attempt+=1
                log=prefix.with_name(prefix.name+f'_try{attempt}').with_suffix('.log').read_text()
                assert 'passed_O: 1' in log and 'passed_LSE: 1' in log,log
                digest[arm]=re.findall(r'\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)',log)
                assert len(digest[arm])==2,log
            assert digest[ARMS[0]]==digest[ARMS[1]]==digest[ARMS[2]],digest
            summary.append({'q':q,'h':16,'rep':rep,'pass':True,'identical_digest':True,'digests':digest})
            (OUT/'correctness.json').write_text(json.dumps(summary,indent=2))
            print('VERIFIED_IDENTICAL',q,rep,flush=True)

def perf():
    # Adjacent A/B/C then C/B/A, identical warmups and sample counts.
    # Large H=16 and H=40 are both retained from the user's previous FA cases.
    file=OUT/'performance.json'
    summary=json.loads(file.read_text()) if file.exists() else []
    for h,q in [(16,8192),(16,16384),(16,170100),(16,510300),(40,170100),(40,510300)]:
        iters=10
        for sweep,arms in enumerate([ARMS,list(reversed(ARMS))]):
            for arm in arms:
                if any(r['h']==h and r['q']==q and r['arm']==arm and r['sweep']==sweep for r in summary):continue
                key=f'perf_h{h}_q{q}_sweep{sweep}_{arm}'
                attempt=next_attempt(OUT/key)
                while True:
                    prefix=OUT / (key+f'_try{attempt}')
                    cmd=['nsys','profile','--trace=cuda','--sample=none','--cpuctxsw=none',
                         '--force-overwrite=true','--export=sqlite',f'--output={prefix}',
                         str(BIN / ('b300_fa_'+arm)),'--b=1',f'--h={h}',f'--q={q}',f'--k={q}',
                         '--d=128','--mask=no','--warmup_iterations=10',f'--iterations={iters}']
                    if monitored_run(cmd,prefix,timeout=900): break
                    attempt+=1
                times,attrs,kernel=kernel_times(prefix.with_suffix('.sqlite'),iters)
                flops=4*h*q*q*128
                row={'h':h,'q':q,'arm':arm,'sweep':sweep,'ms':times,'best_ms':min(times),
                     'median_ms':statistics.median(times),'best_tflops':flops/min(times)/1e9,
                     'attributes':attrs,'kernel':kernel,'trace':str(prefix)}
                summary.append(row)
                (OUT/'performance.json').write_text(json.dumps(summary,indent=2))
                print('PERF',json.dumps({k:v for k,v in row.items() if k not in ['kernel','ms']}),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--phase',choices=['verify','perf','all'],default='all'); a=p.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    hashes={arm:hashlib.sha256((BIN/('b300_fa_'+arm)).read_bytes()).hexdigest() for arm in ARMS}
    old=OUT/'binary_hashes.json'
    if old.exists():assert json.loads(old.read_text())==hashes,'Binary changed: do not mix results across builds'
    old.write_text(json.dumps(hashes,indent=2))
    if a.phase in ['verify','all']: verify()
    if a.phase in ['perf','all']: perf()
    print('DONE',flush=True)
