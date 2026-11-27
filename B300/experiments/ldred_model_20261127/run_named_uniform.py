import hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
audit=json.loads((OUT/'named_uniform_patch_audit.json').read_text())
dest=BIN/'b300_fa_named_uniform';shutil.copy2(OUT/'named_uniform_driver',dest)
for tag in ('p_control','u_not_taken','u_taken'):
    info=audit['variants'][tag];module=OUT/f'named_uniform_{tag}.cubin'
    assert hashlib.sha256(module.read_bytes()).hexdigest()==info['sha256']
    cmd=[str(dest),str(module)]
    if info['gate_filter'] is not None:cmd.append(str(info['gate_filter']))
    stem=f'named_uniform_{tag}';prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
    if not monitored_run(cmd,prefix,timeout=180):raise RuntimeError('Invalid attempt; inspect before retry')
    rows=[json.loads(x) for x in prefix.with_suffix('.log').read_text().splitlines() if x.startswith('{')]
    assert len(rows)==(30 if tag=='p_control' else 15) and all(r['samples']==1180 for r in rows)
    prefix.with_suffix('.results.json').write_text(json.dumps(rows,indent=2))
    print(json.dumps(dict(variant=tag,summary=[r for r in rows if r['delay']==512])),flush=True)
