"""Hash every original entry, then unpack owned files with constrained paths."""
from pathlib import Path, PurePosixPath
import hashlib, json, tarfile
p = Path(__file__).resolve().parent
m = json.loads((p / 'fp8_read_controls_raw_manifest.json').read_text())
a = p / m['archive']; b = a.read_bytes()
assert len(b) == m['bytes'] and hashlib.sha256(b).hexdigest() == m['sha256']
expected = {r['name']:r for r in m['files']}
assert len(expected) == len(m['files'])
with tarfile.open(a, 'r:gz') as t:
    members = t.getmembers()
    assert len(members) == len(expected) and len({x.name for x in members}) == len(expected)
    for x in members:
        name = PurePosixPath(x.name)
        assert x.isfile() and not name.is_absolute() and '..' not in name.parts and len(name.parts) <= 2
        if len(name.parts) == 2:
            assert name.parts[0].startswith(('fp8_read_controls_', 'ncu_fp8_read_'))
            assert name.parts[0].endswith('_outputs') and name.suffix == '.bin'
        target = (p / str(name)).resolve()
        assert target.is_relative_to(p.resolve())
        b = t.extractfile(x).read(); r = expected[x.name]
        assert len(b) == r['bytes'] and hashlib.sha256(b).hexdigest() == r['sha256']
        if x.name in m['dependencies']:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b)
print('RAW_ARCHIVE_VERIFIED', len(expected), m['sha256'])
