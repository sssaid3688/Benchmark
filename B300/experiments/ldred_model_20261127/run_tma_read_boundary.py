from pathlib import Path
import hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
audit=json.loads((OUT/'tma_read_boundary_audit.json').read_text())
for mode in ('early','wait'):
    src=OUT/('tma_read_'+mode)
    assert hashlib.sha256(src.read_bytes()).hexdigest()==audit['variants'][mode]['sha256']
    dst=BIN/('b300_fa_tma_read_'+mode);shutil.copy2(src,dst)
    for smoke in (True,False):
        stem='tma_read_'+mode+('_smoke' if smoke else '')
        prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
        assert monitored_run([str(dst)]+(['smoke'] if smoke else []),prefix,timeout=60),'Invalid run; inspect before retry'
        rows=[json.loads(l) for l in prefix.with_suffix('.log').read_text().splitlines() if l.startswith('{')]
        assert len(rows)==(6 if smoke else 12) and all(r['smoke']==int(smoke) for r in rows)
        assert all(r['samples']==(4 if smoke else 1180) for r in rows)
        prefix.with_suffix('.results.json').write_text(json.dumps(rows,indent=2))
        print('TMA_READ_RUNTIME_PASS',mode,'smoke',smoke,'rows',len(rows),flush=True)
