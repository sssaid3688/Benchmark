"""Verify the terminal SCP's raw archive before any local extraction."""
from pathlib import Path
import hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
m=json.loads((p/'mma_grid_ncu_failure_raw_manifest.json').read_text());f=p/m['archive']
assert f.stat().st_size==m['bytes'] and sha(f.read_bytes())==m['sha256']
small={};checked={}
with tarfile.open(f,'r:gz') as tf:
    for e in tf.getmembers():
        assert e.isfile() and not Path(e.name).is_absolute() and '..' not in Path(e.name).parts
        b=tf.extractfile(e).read();checked[e.name]=sha(b);assert checked[e.name]==m['files'][e.name]
        if '/' not in e.name:small[e.name]=b
assert checked==m['files']
snapshot=p/'mma_grid_ncu_failure_raw_snapshot';assert not snapshot.exists();snapshot.mkdir()
for n,b in small.items():
    (snapshot/n).write_bytes(b)
    if n in ['run_ablation.py','mma_grid_scale_static_audit.json']:continue
    if not n.endswith(('.py','.cu','.json','.sass','.log')):continue
    dest=p/n
    if dest.exists():
        old=dest.read_bytes();assert old==b or old.decode('utf-8').replace('\r\n','\n')==b.decode('utf-8').replace('\r\n','\n'),n
    else:dest.write_bytes(b)
r=dict(status='PASS',archive_sha256=m['sha256'],all_raw_members_verified=len(checked),
       small_members_unpacked=len(small),raw_binary_outputs_kept_in_archive=len(checked)-len(small),
       verified_before_canonical_copy=True)
(p/'mma_grid_ncu_failure_local_verification.json').write_text(json.dumps(r,indent=2)+'\n',encoding='utf-8',newline='\n')
print('FAILED_NCU_RAW_VERIFIED',len(checked))
