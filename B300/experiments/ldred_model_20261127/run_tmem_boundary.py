"""Run the completion and early-clock control cubins under GPU exclusivity."""
import hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
audit=json.loads((OUT/'tmem_boundary_patch_audit.json').read_text())
host=OUT/'tmem_boundary_driver';assert hashlib.sha256(host.read_bytes()).hexdigest()==audit['host_sha256']
dest=BIN/'b300_fa_tmem_boundary';shutil.copy2(host,dest)
for arm in ('wait','early'):
    module=OUT/f'tmem_boundary_{arm}.cubin'
    assert hashlib.sha256(module.read_bytes()).hexdigest()==audit[f'{arm}_cubin_sha256']
    stem=f'tmem_boundary_{arm}'
    prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
    if not monitored_run([str(dest),str(module)],prefix,timeout=180):raise RuntimeError('Invalid attempt; inspect before retry')
    rows=[json.loads(x) for x in prefix.with_suffix('.log').read_text().splitlines() if x.startswith('{')]
    assert len(rows)==18 and all(r['samples']==4*118*r['warps'] for r in rows)
    summary=[{k:v for k,v in r.items() if not k.endswith('_raw')} for r in rows]
    prefix.with_suffix('.summary.json').write_text(json.dumps(summary,indent=2))
    print(json.dumps({'arm':arm,'summary':summary}),flush=True)
