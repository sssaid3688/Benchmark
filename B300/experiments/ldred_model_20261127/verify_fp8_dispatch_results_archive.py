"""Verify all raw bytes; preserve existing canonical dependency files."""
from pathlib import Path,PurePosixPath
import hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
m=json.loads((p/'fp8_dispatch_results_raw_manifest.json').read_text())
assert sha((p/m['archive']).read_bytes())==m['sha256']
expected={r['name']:r for r in m['files']};created=[];preserved=[]
with tarfile.open(p/m['archive']) as t:
    members=t.getmembers();assert len(members)==len(expected) and {r.name for r in members}==set(expected)
    for member in members:
        n=PurePosixPath(member.name)
        assert member.isfile() and not n.is_absolute() and '..' not in n.parts and '\\' not in member.name
        b=t.extractfile(member).read();r=expected[member.name]
        assert len(b)==r['bytes'] and sha(b)==r['sha256']
        f=p/member.name
        if f.exists():preserved.append(member.name)
        else:f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(b);created.append(member.name)
out=dict(all_entries_verified=True,entries=len(expected),created=created,preserved_existing=preserved,
         raw_archive_sha256=m['sha256'])
(p/'fp8_dispatch_results_local_verification.json').write_text(json.dumps(out,indent=2)+'\n')
print('ALL_RAW_ENTRIES_VERIFIED',len(expected),'NEW_FILES',len(created))
