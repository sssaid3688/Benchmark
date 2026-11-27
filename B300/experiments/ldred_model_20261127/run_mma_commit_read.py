import hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
audit=json.loads((OUT/'mma_commit_read_patch_audit.json').read_text())
for tag in ('early','wait'):
    src=OUT/f'mma_commit_read_{tag}';assert hashlib.sha256(src.read_bytes()).hexdigest()==audit[f'{tag}_sha256']
    dest=BIN/f'b300_fa_mma_commit_read_{tag}';shutil.copy2(src,dest)
    stem=f'mma_commit_read_{tag}';prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
    if not monitored_run([str(dest)],prefix,timeout=180):raise RuntimeError('Invalid attempt; inspect before retry')
    rows=[json.loads(l) for l in prefix.with_suffix('.log').read_text().splitlines() if l.startswith('{')]
    assert len(rows)==8 and all(r['samples']==1180 for r in rows)
    prefix.with_suffix('.results.json').write_text(json.dumps(rows,indent=2))
    print(tag,json.dumps(rows),flush=True)
