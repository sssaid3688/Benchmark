"""Hardware pipeline counters only; no SourceCounters or cycle inference."""
from pathlib import Path
import csv,hashlib,json,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
audit=json.loads((OUT/'fp8_conversion_counter_static_audit.json').read_text())
binary=BIN/'b300_fa_fp8_conversion_counter'
assert hashlib.sha256(binary.read_bytes()).hexdigest()==audit['predicated_sha256']
golden=json.loads((OUT/'fp8_conversion_counter_smoke_try0.results.json').read_text())
assert golden['status'].startswith('PASS') and len(golden['rows'])==6
metrics=['smsp__inst_executed_pipe_'+p+'.sum' for p in
         ('alu','fma','fmaheavy','fmalite','xu','adu','cbu','uniform','lsu')]
catalog=(OUT/'fp8_conversion_counter_metric_catalog.csv').read_text()
assert all('"'+m.rsplit('.',1)[0]+'"' in catalog for m in metrics)
records=[]
for n,enabled in [(16,0),(16,1),(64,1),(64,0)]:
    stem=f'ncu_fp8_conversion_counter_n{n}_e{enabled}'
    existing=sorted(OUT.glob(stem+'_try*.ncu-rep'))
    assert len(existing)<=1,'Inspect multiple attempts instead of silently selecting'
    if existing:
        prefix=existing[0].with_suffix('')
        previous=prefix.with_suffix('.log').read_text()
        assert '==PROF== Disconnected' in previous and '==PROF== Report:' in previous
        telemetry=[json.loads(s) for s in prefix.with_suffix('.telemetry.jsonl').read_text().splitlines()]
        assert telemetry and all(not r['foreign'] for r in telemetry)
        print('REUSE_COMPLETED_REPORT',prefix.name,flush=True)
    else:
        prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
        cmd=[NCU,'--clock-control','none','--cache-control','none','--target-processes','all',
             '--metrics',','.join(metrics),'--launch-count','1','--export',str(prefix),str(binary),str(n),str(enabled)]
        assert monitored_run(cmd,prefix,timeout=120),'Invalid profile; inspect before retry'
    log=prefix.with_suffix('.log').read_text()
    rows=[json.loads(s) for s in log.splitlines() if s.startswith('{')]
    assert len(rows)==1 and rows[0]['pass'] and rows[0]['checked']==4096
    out=subprocess.check_output([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv'],text=True)
    prefix.with_suffix('.csv').write_text(out)
    table=list(csv.DictReader(out.splitlines()));vals={}
    # NCU --page raw exports wide columns and a units row on this installation.
    if table and 'Metric Name' in table[0]:
        for row in table:
            if row['Metric Name'] in metrics:vals[row['Metric Name']]=float(row['Metric Value'].replace(',',''))
    else:
        data=[row for row in table if row.get('ID','').isdigit()]
        assert len(data)==1,data
        vals={m:float(data[0][m].replace(',','')) for m in metrics}
    assert set(vals)==set(metrics),vals
    r=dict(iterations=n,enabled=enabled,prefix=prefix.name,counters=vals,golden=rows[0],
           target_warp_instructions=n*128*4 if enabled else 0)
    records.append(r);print(json.dumps(r),flush=True)
    (OUT/'fp8_conversion_counter_hardware.json').write_text(json.dumps(dict(
        status='IN PROGRESS' if len(records)<4 else 'FOUR PROFILES PASS; attribution analysis pending',
        records=records,hardware_counter_only=True,SourceCounters_used=False,timing_used=False,
        executable_sha256=audit['predicated_sha256']),indent=2)+'\n')
