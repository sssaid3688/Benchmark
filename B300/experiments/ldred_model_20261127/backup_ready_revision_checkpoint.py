"""Verify the committed checkpoint and retain canonical files plus raw archives."""
from pathlib import Path
import hashlib
import json
import zipfile

p = Path(__file__).resolve().parent
sha = lambda b: hashlib.sha256(b).hexdigest()
plan = json.loads((p / 'ready_revision_checkpoint_plan.json').read_text())
commit = json.loads((p / 'ready_revision_checkpoint_commit.json').read_text())
assert commit['status'] == 'PASS' and commit['all_committed_bytes_verified']
assert commit['parent'] == plan['parent']
assert set(commit['files']) == set(plan['files'])
items = {}
for relative, expected in plan['files'].items():
    name = Path(relative).name
    raw = (p / name).read_bytes()
    assert sha(raw) == expected, name
    items[name] = raw
for name in ['ready_revision_checkpoint_plan.json', 'ready_revision_checkpoint_commit.json',
             'ready_check_revision_raw.tar.gz', 'ready_model_revision_raw.zip',
             'backup_ready_revision_checkpoint.py']:
    items[name] = (p / name).read_bytes()
assert sha(items['ready_check_revision_raw.tar.gz']) == '49f1d4bcb6ee99d83777518408f191624d6c469d9f1dbbf450a1b51b6a640968'
assert sha(items['ready_model_revision_raw.zip']) == '9cde74dce41486a16a1c5bcd304db3ed36d18288defe77c157cf4450efc4fccb'
dest = p / 'followup_ready_revision_20261128.zip'
assert not dest.exists(), 'Do not overwrite an existing checkpoint backup'
with zipfile.ZipFile(dest, 'x', compression=zipfile.ZIP_DEFLATED) as z:
    for name, raw in items.items():
        z.writestr(name, raw)
with zipfile.ZipFile(dest) as z:
    assert set(z.namelist()) == set(items)
    for name, raw in items.items():
        assert z.read(name) == raw, name
result = dict(status='PASS', commit=commit['commit'], archive=dest.name,
              bytes=dest.stat().st_size, sha256=sha(dest.read_bytes()),
              files={name:dict(bytes=len(raw), sha256=sha(raw)) for name, raw in items.items()},
              raw_archives_preserved=True, all_entries_verified=True)
(p / 'followup_ready_revision_20261128_manifest.json').write_text(
    json.dumps(result, indent=2)+'\n', encoding='utf-8', newline='\n')
print(json.dumps({k:v for k,v in result.items() if k!='files'}, indent=2))
