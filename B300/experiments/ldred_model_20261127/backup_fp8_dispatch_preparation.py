"""Verify and archive raw and canonical results with the remote commit record."""
from pathlib import Path
import hashlib, json, zipfile
p = Path(__file__).resolve().parent
sha = lambda b: hashlib.sha256(b).hexdigest()
mf = 'fp8_dispatch_preparation_followup_manifest.json'
manifest = json.loads((p / mf).read_text())
names = {mf, 'fp8_dispatch_preparation_followup_commit.json'}
for r in manifest['files']:
    b = (p / r['name']).read_bytes()
    assert len(b) == r['bytes'] and sha(b) == r['sha256']
    names.add(r['name'])
for field in ['raw_archive', 'documents_raw_archive']:
    r = manifest[field]; b = (p / r['name']).read_bytes()
    assert len(b) == r['bytes'] and sha(b) == r['sha256']
    names.add(r['name'])
commit = json.loads((p / 'fp8_dispatch_preparation_followup_commit.json').read_text())
assert commit['numeric_model_unchanged'] and commit['diff_check'] == 'PASS' and not commit['goal_complete']
zpath = p / 'followup_fp8_dispatch_preparation_20261128.zip'
assert not zpath.exists()
records = []
with zipfile.ZipFile(zpath, 'w', zipfile.ZIP_DEFLATED) as z:
    for name in sorted(names):
        b = (p / name).read_bytes()
        records.append(dict(name=name, bytes=len(b), sha256=sha(b)))
        z.writestr(name, b)
with zipfile.ZipFile(zpath) as z:
    assert z.testzip() is None and set(z.namelist()) == names
    for r in records:
        b = z.read(r['name']); assert len(b) == r['bytes'] and sha(b) == r['sha256']
result = dict(archive=zpath.name, bytes=zpath.stat().st_size, sha256=sha(zpath.read_bytes()),
              commit=commit['commit'], files=records, all_entries_verified=True, goal_complete=False)
(p / 'fp8_dispatch_preparation_followup_backup_manifest.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8', newline='\n')
print(json.dumps({k:v for k,v in result.items() if k != 'files'}), len(records))
