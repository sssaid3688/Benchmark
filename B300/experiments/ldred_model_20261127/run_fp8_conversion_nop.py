"""Validate unused-CVT NOP control, then attribute hardware counter deltas."""
import csv,hashlib,json,shutil,subprocess,sys
from run_ablation import OUT,BIN,monitored_run,next_attempt
audit=json.loads((OUT/'fp8_conversion_counter_nop_audit.json').read_text())
src=OUT/'fp8_conversion_counter_nop';dst=BIN/'b300_fa_fp8_conversion_nop'
assert hashlib.sha256(src.read_bytes()).hexdigest()==audit['nop_sha256']
if len(sys.argv)>1 and sys.argv[1]=='payload':
    for n in [16,64]:subprocess.run([str(dst),str(n),'0'],check=True)
    r=subprocess.run([str(dst),'1','1'],capture_output=True,text=True)
    print('EXPECTED_NEGATIVE_CONTROL_STDERR '+r.stderr.strip(),flush=True)
    assert r.returncode==4 and 'MISMATCH' in r.stderr
    print(json.dumps(dict(expected_negative_exit=4,pass_check=True)),flush=True)
    sys.exit(0)
shutil.copy2(src,dst);assert hashlib.sha256(dst.read_bytes()).hexdigest()==audit['nop_sha256']
stem='fp8_conversion_nop_smoke';prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
assert monitored_run([sys.executable,__file__,'payload'],prefix,timeout=90)
rows=[json.loads(s) for s in prefix.with_suffix('.log').read_text().splitlines() if s.startswith('{')]
assert len(rows)==3 and rows[-1]['expected_negative_exit']==4
original=json.loads((OUT/'fp8_conversion_counter_smoke_try0.results.json').read_text())['rows']
for r in rows[:2]:
    want=next(v for v in original if v['iterations']==r['iterations'] and v['enabled']==0)
    assert r==want
prefix.with_suffix('.results.json').write_text(json.dumps(dict(status='PASS positive identical outputs and expected negative rejection',rows=rows,executable_sha256=audit['nop_sha256']),indent=2)+'\n')
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
metrics=['smsp__inst_executed_pipe_'+v+'.sum' for v in ('alu','fma','fmaheavy','fmalite','xu','adu','cbu','uniform','lsu')]
records=[]
for n in [16,64]:
    stem=f'ncu_fp8_conversion_nop_n{n}'
    prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
    cmd=[NCU,'--clock-control','none','--cache-control','none','--metrics',','.join(metrics),
         '--launch-count','1','--export',str(prefix),str(dst),str(n),'0']
    assert monitored_run(cmd,prefix,timeout=120)
    log=prefix.with_suffix('.log').read_text();golden=[json.loads(s) for s in log.splitlines() if s.startswith('{')]
    assert len(golden)==1 and golden[0]==next(r for r in rows[:2] if r['iterations']==n)
    out=subprocess.check_output([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv'],text=True)
    prefix.with_suffix('.csv').write_text(out)
    data=[r for r in csv.DictReader(out.splitlines()) if r.get('ID','').isdigit()];assert len(data)==1
    vals={m:float(data[0][m].replace(',','')) for m in metrics}
    record=dict(iterations=n,prefix=prefix.name,counters=vals,golden=golden[0],removed_CVT_warp_instructions=n*128*4)
    records.append(record);print(json.dumps(record),flush=True)
    (OUT/'fp8_conversion_nop_hardware.json').write_text(json.dumps(dict(status='IN PROGRESS' if len(records)<2 else 'TWO PROFILES PASS; attribution analysis pending',records=records,
        executable_sha256=audit['nop_sha256'],hardware_counter_only=True,SourceCounters_used=False,timing_used=False),indent=2)+'\n')
