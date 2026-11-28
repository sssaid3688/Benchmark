"""Hardware-only diagnostic: identical work, dispatch versus pipe stalls.

No SourceCounters/SASS software replay. Counter stall sums are diagnostic,
never converted into a universal latency or full-FA model parameter.
"""
import csv,hashlib,json,os,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
a=json.loads((OUT/'fp8_read_controls_static_audit.json').read_text())
ordinary=json.loads((OUT/'fp8_read_controls_extended_audit.json').read_text())
assert ordinary['configurations']==378 and ordinary['all_equivalent_outputs_bit_identical']
binary=BIN/'b300_fa_fp8_read_controls';assert hashlib.sha256(binary.read_bytes()).hexdigest()==a['driver_sha256']
metrics=['smsp__inst_executed.sum']
metrics+=['smsp__inst_executed_pipe_'+s+'.sum' for s in ['alu','fma','fmaheavy','fmalite','xu','uniform']]
metrics+=['smsp__warps_issue_stalled_'+s+'.sum' for s in ['dispatch_stall','math_pipe_throttle','short_scoreboard','not_selected','wait']]
records=[]
for c,mode in [('rz','original'),('rz','off'),('r4','original'),('r4','off'),('r5','original'),('r5','off')]:
    v=next(v for v in a['variants'] if (v['c_source'],v['fma_reuse'])==(c,mode))
    cubin=OUT/v['filename'];assert hashlib.sha256(cubin.read_bytes()).hexdigest()==v['sha256']
    stem=f'ncu_fp8_read_{c}_{mode}';prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
    outputs=OUT/(prefix.name+'_outputs');outputs.mkdir(exist_ok=False)
    env=dict(os.environ,FP8_ROTATION_OUTPUT_DIR=str(outputs),FP8_FMA_KEPT='128')
    cmd=[NCU,'--clock-control','none','--cache-control','none','--kernel-name-base','mangled',
         '--kernel-name','regex:^_Z11fp8_overlapILi3ELi1EE','--launch-skip','160','--launch-count','1',
         '--metrics',','.join(metrics),'--export',str(prefix),str(binary),str(cubin)]
    assert monitored_run(cmd,prefix,env,timeout=180)
    log=prefix.with_suffix('.log').read_text();goldens=[json.loads(s) for s in log.splitlines() if s.startswith('{')]
    assert len(goldens)==18 and all(r['max_abs_error']<=1e-6 for r in goldens)
    text=subprocess.check_output([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv'],text=True)
    prefix.with_suffix('.csv').write_text(text)
    rows=[r for r in csv.DictReader(text.splitlines()) if r.get('ID','').isdigit()];assert len(rows)==1
    vals={m:float(rows[0][m].replace(',','')) for m in metrics}
    records.append(dict(c_source=c,fma_reuse=mode,prefix=prefix.name,counters=vals,
        target_mask=3,target_iterations=2048,launch_skip=160,golden_configurations=18,
        driver_sha256=a['driver_sha256'],cubin_sha256=v['sha256']))
    (OUT/'fp8_read_hardware.json').write_text(json.dumps(dict(status='SIX HARDWARE PROFILES PASS' if len(records)==6 else 'IN PROGRESS',
        records=records,SourceCounters_used=False,full_FA_timing_used=False,
        profiling_time_used_as_model_parameter=False),indent=2)+'\n')
    print(json.dumps(dict(c_source=c,mode=mode,counters=vals)),flush=True)
