"""Verify raw GPU archive and preserve existing canonical inputs."""
from pathlib import Path,PurePosixPath
import hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
m=json.loads((p/'dispatch_coupling_gpu_raw_manifest.json').read_text());assert sha((p/m['archive']).read_bytes())==m['sha256']
expected={r['name']:r for r in m['files']};created=[];preserved=[]
with tarfile.open(p/m['archive']) as t:
    members=t.getmembers();assert len(members)==len(expected) and {x.name for x in members}==set(expected)
    for x in members:
        n=PurePosixPath(x.name);assert x.isfile() and not n.is_absolute() and '..' not in n.parts and '\\' not in x.name
        b=t.extractfile(x).read();r=expected[x.name];assert len(b)==r['bytes'] and sha(b)==r['sha256']
        f=p/x.name
        if f.exists():preserved.append(x.name)
        else:f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(b);created.append(x.name)
out=dict(all_entries_verified=True,entries=len(expected),raw_archive_sha256=m['sha256'],created=created,preserved_existing=preserved)
(p/'dispatch_coupling_local_verification.json').write_text(json.dumps(out,indent=2)+'\n')
print('RAW_GPU_VERIFIED',len(expected),'NEW_FILES',len(created))
