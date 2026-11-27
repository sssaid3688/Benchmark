"""Sequential completion/handoff and TMEM-store calibration, then role sensitivity.

No concurrent GPU jobs are started by this controller. External interference
invalidates an attempt and stops the controller for explicit inspection.
"""
from collections import defaultdict
import hashlib,json,shutil,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
from analyze_primitives import fit

done=OUT/'tail_calibration_status.json'
state=json.loads(done.read_text()) if done.exists() else {}
def save():done.write_text(json.dumps(state,indent=2))

if not state.get('mma_ready_handoff'):
    src=OUT/'mma_ready_handoff';audit=json.loads((OUT/'mma_ready_handoff_audit.json').read_text())
    assert hashlib.sha256(src.read_bytes()).hexdigest()==audit['sha256']
    dest=BIN/'b300_fa_mma_ready_handoff';shutil.copy2(src,dest)
    prefix=OUT/f'mma_ready_handoff_try{next_attempt(OUT/"mma_ready_handoff")}'
    if not monitored_run([str(dest)],prefix,timeout=60):raise RuntimeError('Inspect invalid MMA handoff attempt')
    rows=[json.loads(s) for s in prefix.with_suffix('.log').read_text().splitlines() if s.startswith('{')]
    assert len(rows)==24 and all(r['samples']==354 for r in rows)
    prefix.with_suffix('.summary.json').write_text(json.dumps(rows,indent=2))
    state['mma_ready_handoff']=str(prefix);save();print('MMA_READY_DONE',flush=True)

if not state.get('tmem_store_probe'):
    src=OUT/'tmem_store_probe';audit=json.loads((OUT/'tmem_store_probe_audit.json').read_text())
    cubin=OUT/'tmem_store_probe.cubin'
    assert hashlib.sha256(cubin.read_bytes()).hexdigest()==audit['cubin_sha256']
    dest=BIN/'b300_fa_tmem_store_probe';shutil.copy2(src,dest)
    prefix=OUT/f'tmem_store_probe_try{next_attempt(OUT/"tmem_store_probe")}'
    if not monitored_run([str(dest),str(cubin)],prefix,timeout=60):raise RuntimeError('Inspect invalid store attempt')
    groups=defaultdict(list)
    for line in prefix.with_suffix('.log').read_text().splitlines():
        if line.startswith('{'):
            row=json.loads(line);groups[row['n'],row['warps']].append(row)
    assert len(groups)==9
    fits=[]
    for (n,warps),rows in sorted(groups.items()):
        rows.sort(key=lambda r:r['iterations']);assert [r['iterations'] for r in rows]==[64,256,1024]
        result=fit([r['iterations'] for r in rows],[r['min_cycles'] for r in rows])
        result.update(n=n,warps=warps,input_points=rows,
          median_fit=fit([r['iterations'] for r in rows],[r['median_cycles'] for r in rows]),
          interpretation='dependent STTM + wait + source-register overwrite + loop; not pure store latency')
        fits.append(result)
    prefix.with_suffix('.fit.json').write_text(json.dumps(fits,indent=2))
    state['tmem_store_probe']=str(prefix);save();print('STORE_PROBE_DONE',flush=True)

subprocess.run(['python3',str(OUT/'run_role_delay.py')],check=True)
print('TAIL_CALIBRATIONS_AND_ROLE_DELAY_DONE',flush=True)
