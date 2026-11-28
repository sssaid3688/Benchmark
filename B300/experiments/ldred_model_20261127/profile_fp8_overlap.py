"""Validate conversion loop counts with hardware counters, not source replay."""
import csv,hashlib,json,subprocess,sys
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
stem='fp8_overlap_normal' if len(sys.argv)>1 and sys.argv[1]=='normal' else 'fp8_overlap'
audit=json.loads((OUT/(stem+'_static_audit.json')).read_text())
binary=BIN/('b300_fa_'+stem);cubin=OUT/(stem+'_pure.cubin')
assert hashlib.sha256(binary.read_bytes()).hexdigest()==audit['driver_sha256']
assert hashlib.sha256(cubin.read_bytes()).hexdigest()==audit['cubin_sha256']
normal=json.loads((OUT/(stem+'_try0.results.json')).read_text());assert len(normal['rows'])==54
metrics=['smsp__inst_executed_pipe_'+v+'.sum' for v in ('alu','fma','fmaheavy','fmalite','xu','uniform')]
metrics+=['smsp__inst_executed_pipe_alu.avg.peak_sustained','smsp__inst_executed.sum']
records=[]
for skip,n in [(0,128),(20,512)]:
    profile_stem=f'ncu_{stem}_cvt_n{n}';prefix=OUT/f'{profile_stem}_try{next_attempt(OUT/profile_stem)}'
    cmd=[NCU,'--clock-control','none','--cache-control','none',
         '--kernel-name-base','mangled','--kernel-name','regex:^_Z11fp8_overlapILi3ELi0EE',
         '--launch-skip',str(skip),'--launch-count','1','--metrics',','.join(metrics),
         '--export',str(prefix),str(binary),str(cubin)]
    assert monitored_run(cmd,prefix,timeout=180)
    log=prefix.with_suffix('.log').read_text();goldens=[json.loads(s) for s in log.splitlines() if s.startswith('{')]
    assert len(goldens)==54 and all(r['max_abs_error']<=1e-6 for r in goldens)
    out=subprocess.check_output([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv'],text=True)
    prefix.with_suffix('.csv').write_text(out)
    data=[r for r in csv.DictReader(out.splitlines()) if r.get('ID','').isdigit()];assert len(data)==1
    vals={m:float(data[0][m].replace(',','')) for m in metrics}
    record=dict(iterations=n,launch_skip=skip,prefix=prefix.name,counters=vals,
        expected_target_warp_instructions=4*n*128,golden_configurations=54)
    records.append(record);print(json.dumps(record),flush=True)
    (OUT/(stem+'_hardware.json')).write_text(json.dumps(dict(status='IN PROGRESS' if len(records)<2 else 'TWO PROFILES PASS; count analysis pending',records=records,
        driver_sha256=audit['driver_sha256'],cubin_sha256=audit['cubin_sha256'],hardware_counter_only=True,
        SourceCounters_used=False,timing_used=False),indent=2)+'\n')
