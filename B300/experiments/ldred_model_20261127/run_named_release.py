import argparse,hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
audit=json.loads((OUT/'named_release_patch_audit.json').read_text())
ap=argparse.ArgumentParser();ap.add_argument('--arms',nargs='+',default=['gate']);args=ap.parse_args()
for arm in args.arms:
    host=OUT/f'named_release_{arm}'
    assert hashlib.sha256(host.read_bytes()).hexdigest()==audit['hashes'][arm]
    dest=BIN/f'b300_fa_named_release_{arm}';shutil.copy2(host,dest)
    prefix=OUT/f'named_release_{arm}_try{next_attempt(OUT/f"named_release_{arm}")}'
    cmd=[str(dest)]+(['--allow-early'] if arm=='early' else [])
    if not monitored_run(cmd,prefix,timeout=180):raise RuntimeError('Invalid attempt; inspect before retry')
    rows=[json.loads(x) for x in prefix.with_suffix('.log').read_text().splitlines() if x.startswith('{')]
    assert len(rows)==15 and all(r['samples']==1180 for r in rows)
    prefix.with_suffix('.results.json').write_text(json.dumps(rows,indent=2))
    print(json.dumps(dict(arm=arm,results=rows)),flush=True)
