"""Eight finite hardware-only NCU processes; stop on failure, do not retry implicitly."""
from pathlib import Path
import hashlib,json,os,re,struct,subprocess
from run_ablation import OUT,monitored_run
ncu='/opt/nvidia/nsight-compute/2025.3.1/ncu';sha=lambda b:hashlib.sha256(b).hexdigest()
plan=json.loads((OUT/'mma_grid_ncu_plan.json').read_text());a=json.loads((OUT/'mma_grid_ncu_static_audit.json').read_text())
b=OUT/'mma_grid_ncu';assert sha(b.read_bytes())==a['executable_sha256']
words=json.loads((OUT/'mma_grid_scale_static_audit.json').read_text())['full_machine_words']
code=b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in words);assert len(code)==25984
env=dict(os.environ);env.pop('CUDA_DISABLE_PTX_JIT',None);env.pop('CUDA_FORCE_PTX_JIT',None)
record=OUT/'mma_grid_ncu_runs.json';assert not record.exists();rows=[]
for order,tiles in enumerate(plan['order']):
    prefix=OUT/f'mma_grid_ncu_o{order}_n{tiles}';folder=OUT/(prefix.name+'_outputs')
    assert not folder.exists() and not prefix.with_suffix('.log').exists();folder.mkdir()
    cmd=[ncu,'--clock-control','base','--pipeline-boost-state','stable','--cache-control','none','--replay-mode','kernel',
         '--kernel-name-base','demangled','--kernel-name','regex:mma_grid_scale','--launch-skip','10','--launch-count','10',
         '--metrics',','.join(plan['metrics']),'--export',str(prefix),str(b),str(folder),'74',str(tiles)]
    assert monitored_run(cmd,prefix,env,180),'Invalid profile; inspect, no automatic retry'
    log=prefix.with_suffix('.log').read_text();assert 'MMA_GRID_SCALE_ALL_PASS' in log and 'MAXCLUSTERS=74' in log
    configs=[json.loads(x) for x in log.splitlines() if x.startswith('{')];assert len(configs)==1 and configs[0]['pass']
    passes=[x for x in log.splitlines() if x.startswith('==PROF== Profiling ')];assert len(passes)==10 and all(re.search(r'\b1 pass(?:\b|es)',x) for x in passes)
    report=prefix.with_suffix('.ncu-rep').read_bytes();assert report.count(code)==1
    with prefix.with_suffix('.csv').open('w') as f:
        subprocess.run([ncu,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv','--print-units','base'],stdout=f,check=True)
    rows.append(dict(order=order,tiles=tiles,key=prefix.name,config=configs[0],executable_sha256=a['executable_sha256'],
                     report_sha256=sha(report),complete_25984_byte_device_code_matches=True,one_pass_per_profiled_kernel=True,
                     log_sha256=sha(prefix.with_suffix('.log').read_bytes())))
    record.write_text(json.dumps(rows,indent=2)+'\n');print('MMA_GRID_BASE_RECORDED',order,tiles,flush=True)
print('MMA_GRID_BASE_ALL8_DONE',flush=True)
