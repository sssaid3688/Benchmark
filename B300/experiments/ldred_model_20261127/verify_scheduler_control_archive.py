"""Verify all archived bytes; unpack small review artifacts without duplicating output arrays."""
from pathlib import Path
import hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
m=json.loads((p/'scheduler_control_raw_manifest.json').read_text());f=p/m['archive']
assert f.stat().st_size==m['bytes'] and sha(f.read_bytes())==m['sha256']
small={};checked={}
with tarfile.open(f,'r:gz') as tf:
    for entry in tf.getmembers():
        assert entry.isfile() and not Path(entry.name).is_absolute() and '..' not in Path(entry.name).parts
        data=tf.extractfile(entry).read();checked[entry.name]=sha(data);assert checked[entry.name]==m['files'][entry.name]
        if '/' not in entry.name:small[entry.name]=data
assert checked==m['files'] and len(checked)==389
snapshot=p/'scheduler_control_raw_snapshot';assert not snapshot.exists();snapshot.mkdir()
preserved=[]
for name,data in small.items():
    (snapshot/name).write_bytes(data)
    if name in ['dispatch_yield_candidate.py','pipeline_cycle_bound.py','dependency_model.py','sass_schedule.py','run_ablation.py','ceiling_comparison.json']:continue
    if not name.endswith(('.py','.json','.cpp','.ptx','.sass','.txt','.log')):continue
    dest=p/name
    if dest.exists():
        local=dest.read_bytes();assert local==data or local.decode('utf-8').replace('\r\n','\n')==data.decode('utf-8').replace('\r\n','\n'),name
        preserved.append(dict(file=name,raw_sha256=sha(data),canonical_sha256=sha(local)))
    else:dest.write_bytes(data)
out=dict(status='PASS',archive_sha256=m['sha256'],raw_members_verified=389,small_members_unpacked=len(small),
         output_bin_files_kept_in_verified_raw_archive=312,all_verified_before_canonical_copy=True,
         preserved_local_files=preserved)
(p/'scheduler_control_local_verification.json').write_text(json.dumps(out,indent=2)+'\n',encoding='utf-8',newline='\n')
print('ALL_389_RAW_MEMBERS_VERIFIED',len(small),'small artifacts unpacked')
