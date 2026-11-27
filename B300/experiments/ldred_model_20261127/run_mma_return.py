"""Run only an audited independent TC/CTA-return calibration copy."""
import hashlib,json,re,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
src=OUT/'mma_return_boundary'
audit=json.loads((OUT/'mma_return_patch_audit.json').read_text())
assert hashlib.sha256(src.read_bytes()).hexdigest()==audit['patched_sha256']
sass=(OUT/'mma_return_boundary.sass').read_text()
functions=sass.split('Function : ')[1:];assert len(functions)==8
for part in functions:
 name=part.splitlines()[0].strip();m=re.search(r'ELb([01])ELi([1248])EE',name);assert m
 n=int(m[2]);assert len(re.findall(r'UTCQMMA\.',part))==n,(name,n)
dest=BIN/'b300_fa_mma_return';shutil.copy2(src,dest)
prefix=OUT/f'mma_return_try{next_attempt(OUT/"mma_return")}'
if not monitored_run([str(dest)],prefix,timeout=90):raise RuntimeError('Invalid attempt; inspect before retry')
rows=[json.loads(x) for x in prefix.with_suffix('.log').read_text().splitlines() if x.startswith('{')]
assert len(rows)==72 and all(r['samples']==472 for r in rows)
assert all(r['static_smem']+r['dynamic_smem']==179632 for r in rows)
assert len({(r['ts'],r['commands'],r['consumers'],r['mode']) for r in rows})==72
prefix.with_suffix('.summary.json').write_text(json.dumps(rows,indent=2))
print('MMA_RETURN_DONE',flush=True)
