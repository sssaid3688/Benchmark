"""Local verification precedes copying or normalizing any raw experiment artifact."""
from pathlib import Path
import hashlib,json,tarfile
p=Path(__file__).resolve().parent
sha=lambda b:hashlib.sha256(b).hexdigest()
m=json.loads((p/'mma_grid_scale_raw_manifest.json').read_text());f=p/m['archive']
assert f.stat().st_size==m['bytes'] and sha(f.read_bytes())==m['sha256']
small,checked={},{}
with tarfile.open(f,'r:gz') as tf:
    for e in tf.getmembers():
        assert e.isfile() and not Path(e.name).is_absolute() and '..' not in Path(e.name).parts
        b=tf.extractfile(e).read();checked[e.name]=sha(b);assert checked[e.name]==m['files'][e.name]
        if '/' not in e.name:small[e.name]=b
assert checked==m['files']
snapshot=p/'mma_grid_scale_raw_snapshot';assert not snapshot.exists();snapshot.mkdir()
preserved=[]
for n,b in small.items():
    (snapshot/n).write_bytes(b)
    if n in ['run_ablation.py','copy_mma_stream_ordered_build_command.json','ceiling_comparison.py','ceiling_comparison.json']:continue
    if not n.endswith(('.py','.cu','.json','.sass','.ptx','.log','.txt')):continue
    dest=p/n
    if dest.exists():
        old=dest.read_bytes();assert old==b or old.decode('utf-8').replace('\r\n','\n')==b.decode('utf-8').replace('\r\n','\n'),n
        preserved.append(dict(file=n,raw_sha256=sha(b),canonical_sha256=sha(old)))
    else:dest.write_bytes(b)
r=dict(status='PASS',archive_sha256=m['sha256'],raw_members_verified=len(checked),small_members_unpacked=len(small),
       binary_outputs_retained_in_verified_archive=len(checked)-len(small),all_verified_before_canonical_copy=True,preserved_local_files=preserved)
(p/'mma_grid_scale_local_verification.json').write_text(json.dumps(r,indent=2)+'\n',encoding='utf-8',newline='\n')
print('ALL_RAW_GRID_MEMBERS_VERIFIED',len(checked),'SMALL',len(small))
