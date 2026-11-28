"""Prepare explicit owned text evidence, preserving all raw bytes first."""
from pathlib import Path
import hashlib, json, tarfile, zipfile
p = Path(__file__).resolve().parent
sha = lambda b: hashlib.sha256(b).hexdigest()
raw = json.loads((p / 'fp8_dispatch_preparation_raw_manifest.json').read_text())
assert sha((p / raw['archive']).read_bytes()) == raw['sha256']
names = {r['name'] for r in raw['files'] if '/' not in r['name']
         and r['name'] not in raw['dependencies']
         and Path(r['name']).suffix in {'.py', '.sass', '.json', '.jsonl', '.log', '.csv'}}
extras = ['CONTINUATION.md', 'GLOBAL_HANDOFF_AND_MEMORY.md', 'create_fp8_dispatch_checkpoint.py', 'THEORETICAL_CEILING.md', 'FP8_SOURCE_SWAP_AND_YIELD.md',
          'ceiling_comparison.py', 'ceiling_comparison.json', 'verify_fp8_dispatch_preparation_archive.py',
          'package_fp8_dispatch_preparation.py', 'commit_fp8_dispatch_preparation.py', 'backup_fp8_dispatch_preparation.py']
docs = p / 'fp8_dispatch_preparation_documents_raw.tar.gz'
assert not docs.exists()
with tarfile.open(docs, 'w:gz') as t:
    for name in extras:
        t.add(p / name, arcname=name, recursive=False)
names.update(extras)
names.add('fp8_dispatch_preparation_raw_manifest.json')
records = []; changed = []
for name in sorted(names):
    f = p / name; b = f.read_bytes()
    normalized = ('\n'.join(line.rstrip() for line in b.decode('utf-8').splitlines()).rstrip('\n') + '\n').encode('utf-8')
    if b != normalized:
        changed.append(dict(name=name, raw_sha256=sha(b), canonical_sha256=sha(normalized)))
        f.write_bytes(normalized)
    records.append(dict(name=name, bytes=len(normalized), sha256=sha(normalized)))
manifest = dict(status='Static preparation verified and raw1-yield hypothesis rejected; new GPU runs still queued',
                files=records, format_normalizations=changed,
                raw_archive=dict(name=raw['archive'], bytes=raw['bytes'], sha256=raw['sha256']),
                documents_raw_archive=dict(name=docs.name, bytes=docs.stat().st_size, sha256=sha(docs.read_bytes())),
                audit_hashes_refer_to_original_raw_bytes=True, overall_goal_complete=False)
mf = p / 'fp8_dispatch_preparation_followup_manifest.json'
mf.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8', newline='\n')
bundle = p / 'fp8_dispatch_preparation_text_transfer.zip'
with zipfile.ZipFile(bundle, 'w', zipfile.ZIP_DEFLATED) as z:
    for name in sorted(names | {mf.name}):
        z.write(p / name, name)
print(json.dumps(dict(files=len(records), normalizations=len(changed), transfer_bytes=bundle.stat().st_size)))
