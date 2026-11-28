from pathlib import Path
import hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
audit=json.loads((OUT/'tma_read_gaps_audit.json').read_text())
# Reverse variant order relative to the first test; gaps are independent controls.
for gap in (7,3):
    for mode in ('wait','early'):
        stem=f'tma_read_gap{gap}_{mode}';src=OUT/stem
        assert hashlib.sha256(src.read_bytes()).hexdigest()==audit[stem]['sha256']
        dst=BIN/('b300_fa_'+stem);shutil.copy2(src,dst)
        prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
        assert monitored_run([str(dst)],prefix,timeout=60),'Invalid run; inspect before retry'
        rows=[json.loads(l) for l in prefix.with_suffix('.log').read_text().splitlines() if l.startswith('{')]
        assert len(rows)==12 and all(r['samples']==1180 and r['smoke']==0 for r in rows)
        prefix.with_suffix('.results.json').write_text(json.dumps(rows,indent=2))
        print('TMA_READ_GAP_RUNTIME_PASS',gap,mode,len(rows),flush=True)
