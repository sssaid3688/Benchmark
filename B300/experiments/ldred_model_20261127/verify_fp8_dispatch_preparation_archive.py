"""Verify immutable preparation snapshot; leave existing dependency files intact."""
from pathlib import Path,PurePosixPath
import hashlib,json,tarfile
p=Path(__file__).resolve().parent
m=json.loads((p/'fp8_dispatch_preparation_raw_manifest.json').read_text())
a=p/m['archive'];b=a.read_bytes()
assert len(b)==m['bytes'] and hashlib.sha256(b).hexdigest()==m['sha256']
expected={r['name']:r for r in m['files']};assert len(expected)==len(m['files'])
with tarfile.open(a,'r:gz') as t:
    members=t.getmembers();assert len(members)==len(expected) and len({x.name for x in members})==len(expected)
    for x in members:
        name=PurePosixPath(x.name)
        assert x.isfile() and not name.is_absolute() and len(name.parts)==1 and '..' not in name.parts
        target=(p/str(name)).resolve();assert target.is_relative_to(p.resolve())
        b=t.extractfile(x).read();r=expected[x.name]
        assert len(b)==r['bytes'] and hashlib.sha256(b).hexdigest()==r['sha256']
        if x.name not in m['dependencies']:target.write_bytes(b)
print('PREPARATION_RAW_VERIFIED',len(expected),m['sha256'])
