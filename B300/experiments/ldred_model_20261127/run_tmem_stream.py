"""Whole-loop TMEM throughput diagnostic; no FA timings used."""
import hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
host=OUT/'tmem_stream_driver';module=OUT/'tmem_stream_probe.cubin'
dest=BIN/'b300_fa_tmem_stream';shutil.copy2(host,dest)
prefix=OUT/f'tmem_stream_try{next_attempt(OUT/"tmem_stream")}'
prefix.with_suffix('.inputs.json').write_text(json.dumps({
    x.name:hashlib.sha256(x.read_bytes()).hexdigest()
    for x in (host,module,OUT/'tmem_stream_probe.cu',OUT/'tmem_stream_probe.ptx')},indent=2))
if not monitored_run([str(dest),str(module)],prefix,timeout=180):
    raise RuntimeError('Invalid attempt; inspect before retry')
rows=[json.loads(x) for x in prefix.with_suffix('.log').read_text().splitlines() if x.startswith('{')]
assert len(rows)==72 and all(r['samples']==10 for r in rows)
prefix.with_suffix('.results.json').write_text(json.dumps(rows,indent=2))
for mode in range(3):
    for stride in (64,128):
        groups=[]
        for warps in (1,2,4,8):
            q={r['iterations']:r for r in rows if (r['mode'],r['stride'],r['warps'])==(mode,stride,warps)}
            slope=(q[1024]['global_min']-q[64]['global_min'])/960
            error=q[256]['global_min']-(q[64]['global_min']+192*slope)
            groups.append(dict(warps=warps,slope=slope,holdout256_error=error))
        print(json.dumps(dict(mode=mode,stride=stride,groups=groups)),flush=True)
