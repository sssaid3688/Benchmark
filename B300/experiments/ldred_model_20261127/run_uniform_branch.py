import sys,hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
audit=json.loads((OUT/'uniform_branch_patch_audit.json').read_text())
dest=BIN/'b300_fa_uniform_branch';shutil.copy2(OUT/'uniform_branch_driver',dest)
for tag in (sys.argv[1:] or ('fallthrough','taken_next','taken_skip','taken_dynamic')):
    module=OUT/f'uniform_branch_{tag}.cubin'
    assert hashlib.sha256(module.read_bytes()).hexdigest()==audit['variants'][tag]['sha256']
    stem=f'uniform_branch_{tag}';prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
    if not monitored_run([str(dest),str(module)],prefix,timeout=180):raise RuntimeError('Invalid run; inspect before retry')
    rows=[json.loads(l) for l in prefix.with_suffix('.log').read_text().splitlines() if l.startswith('{')]
    assert len(rows)==27 and all(r['samples']==10 and r['static_shared']+r['dynamic_shared']==179632 for r in rows)
    prefix.with_suffix('.results.json').write_text(json.dumps(rows,indent=2))
    fits=[]
    for pairs in (16,32,64):
        for mask in (1,15,4369):
            vals={r['iterations']:r['min'] for r in rows if r['pairs']==pairs and r['mask']==mask}
            slope=(vals[1024]-vals[64])/960;intercept=vals[64]-64*slope
            fits.append(dict(nominal_pairs=pairs,branch_pairs=pairs-1,mask=mask,cycles_per_loop=slope,
                intercept=intercept,heldout_256_error=vals[256]-(256*slope+intercept)))
    prefix.with_suffix('.fit.json').write_text(json.dumps(fits,indent=2))
    print(tag,json.dumps(fits),flush=True)
