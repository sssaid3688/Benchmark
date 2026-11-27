"""Same-binary delay sensitivity, diagnostic only; never a theoretical input.

10 warmups then 10 GPU samples/config. NCU base clocks, one pass, raw times.
Golden plus output hashes gate performance. All delays preserve arithmetic.
"""
import csv,hashlib,json,os,re,statistics,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
EXE=BIN/'b300_fa_role_delay'
audit=json.loads((OUT/'role_delay_audit.json').read_text())
sha=hashlib.sha256(EXE.read_bytes()).hexdigest();assert sha==audit['sha256']
assert all(not a['arithmetic_and_tensor_differences_from_native'] for a in audit['kernels'].values()),'Review arithmetic differences before running'
manifest=OUT/'role_delay_results.json'
result=json.loads(manifest.read_text()) if manifest.exists() else {'sha256':sha,'verify':[],'perf':[]}
assert result['sha256']==sha,'Do not mix binaries'
def save():manifest.write_text(json.dumps(result,indent=2))
def run_once(cmd,stem,env=None):
    prefix=OUT/(stem+f'_try{next_attempt(OUT/stem)}')
    if not monitored_run(cmd,prefix,env=env,timeout=900):
        raise RuntimeError('Invalid run; inspect interference before resuming')
    return prefix

for role,delay,native in [(0,0,True),(0,0,False),(1,512,False),(2,512,False),(3,512,False)]:
    key=f'verify_native{int(native)}_r{role}_d{delay}'
    if any(r['key']==key for r in result['verify']):continue
    exe=BIN/'b300_fa_ldred32' if native else EXE
    env=dict(os.environ,FA_OUTPUT_DIGEST='1',FA_DELAY_ROLE=str(role),FA_DELAY_CYCLES=str(delay))
    cmd=[str(exe),'--b=1','--h=16','--q=8193','--k=8193','--d=128','--mask=no',
         '--verify','--warmup_iterations=0','--iterations=1']
    prefix=run_once(cmd,'role_delay_'+key,env)
    log=prefix.with_suffix('.log').read_text()
    assert 'passed_O: 1' in log and 'passed_LSE: 1' in log
    digests=re.findall(r'\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)',log)
    assert len(digests)==2
    if result['verify']:assert digests==[tuple(x) for x in result['verify'][0]['digests']]
    result['verify'].append({'key':key,'digests':digests,'prefix':str(prefix),'pass':True});save()

configs=[(0,0,True),(0,0,False)]+[(r,d,False) for d in [64,128,256,512] for r in [1,2,3]]
for sweep,ordered in enumerate([configs,list(reversed(configs))]):
  for role,delay,native in ordered:
    key=f's{sweep}_native{int(native)}_r{role}_d{delay}'
    if any(r['key']==key for r in result['perf']):continue
    exe=BIN/'b300_fa_ldred32' if native else EXE
    env=dict(os.environ,FA_DELAY_ROLE=str(role),FA_DELAY_CYCLES=str(delay))
    metrics=['gpu__time_duration.sum','gpc__cycles_elapsed.avg.per_second','sm__cycles_elapsed.avg']
    stem='role_delay_perf_'+key;prefix=OUT/(stem+f'_try{next_attempt(OUT/stem)}')
    cmd=[NCU,'--clock-control','base','--pipeline-boost-state','stable','--cache-control','none',
         '--kernel-name-base','demangled','--kernel-name','regex:Sm100FmhaFwdKernelTmaWarpspecialized',
         '--launch-skip','10','--launch-count','10','--metrics',','.join(metrics),
         '--force-overwrite','--export',str(prefix),str(exe),'--b=1','--h=16',
         '--q=170100','--k=170100','--d=128','--mask=no',
         '--warmup_iterations=10','--iterations=10']
    if not monitored_run(cmd,prefix,env=env,timeout=900):raise RuntimeError('Invalid run; inspect before resuming')
    with prefix.with_suffix('.csv').open('w') as f:
      subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv','--print-units','base'],stdout=f,check=True)
    with prefix.with_suffix('.csv').open() as f:rows=list(csv.DictReader(f))
    units=rows[0];assert units['gpu__time_duration.sum'] in ('nsecond','ns'),units['gpu__time_duration.sum']
    rows=[r for r in rows if r.get('ID','').isdigit()];assert len(rows)==10,len(rows)
    def vals(k):return [float(r[k].replace(',','')) for r in rows]
    assert vals('profiler__replayer_passes')==[1.0]*10
    times=[x/1e6 for x in vals('gpu__time_duration.sum')]
    clock=vals('gpc__cycles_elapsed.avg.per_second');assert all(1.07e9<x<1.10e9 for x in clock),clock
    result['perf'].append(dict(key=key,role=role,delay=delay,native=native,sweep=sweep,
      ms=times,best_ms=min(times),median_ms=statistics.median(times),clock_hz=clock,
      measured_sm_cycles=vals('sm__cycles_elapsed.avg'),prefix=str(prefix),
      interpretation='diagnostic sensitivity only; not theoretical cycles or primary FA performance'))
    save();print('ROLE_DELAY',key,statistics.median(times),flush=True)
print('ROLE_DELAY_DONE',flush=True)
