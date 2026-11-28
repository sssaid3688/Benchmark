"""Verify every downloaded raw member before copying reviewable canonical artifacts."""
from pathlib import Path
import hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
m=json.loads((p/'native_reuse_control_raw_manifest.json').read_text())
f=p/m['archive'];assert sha(f.read_bytes())==m['sha256'] and f.stat().st_size==m['bytes']
snapshot=p/'native_reuse_raw_snapshot';snapshot.mkdir(exist_ok=True)
assert {x.name for x in snapshot.iterdir()} <= set(m['files'])
preserved=[]
with tarfile.open(f,'r:gz') as tf:
    assert len(tf.getmembers())==len(m['files'])==71
    payload={}
    for member in tf.getmembers():
        assert member.isfile() and Path(member.name).name==member.name
        data=tf.extractfile(member).read();assert sha(data)==m['files'][member.name]
        payload[member.name]=data
    for name,data in payload.items():
        target=snapshot/name
        if target.exists():assert target.read_bytes()==data
        else:target.write_bytes(data)
        if name.startswith('native_reuse_') and name.endswith(('.json','.log','.telemetry.jsonl')):
            dest=p/name
            if dest.exists():assert dest.read_bytes()==data
            else:dest.write_bytes(data)
        elif name in ['native_wait_samples_audit.json']:
            local=(p/name).read_bytes();assert json.loads(local)==json.loads(data)
            preserved.append(dict(file=name,raw_sha256=sha(data),canonical_sha256=sha(local),json_equal=True))
out=dict(status='PASS',members_verified=71,raw_archive_sha256=m['sha256'],snapshot=str(snapshot.resolve()),
         all_members_verified_before_normalization=True,preserved_equivalent_local_files=preserved)
(p/'native_reuse_local_verification.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps(out,indent=2))
