"""Check every raw byte before unpacking small artifacts into the local workspace."""
from pathlib import Path
import hashlib, json, tarfile
p = Path(__file__).resolve().parent
sha = lambda b: hashlib.sha256(b).hexdigest()
m = json.loads((p/'scheduler_writer_raw_manifest.json').read_text())
f = p/m['archive']
assert f.stat().st_size == m['bytes'] and sha(f.read_bytes()) == m['sha256']
small, checked = {}, {}
with tarfile.open(f,'r:gz') as tf:
    for entry in tf.getmembers():
        assert entry.isfile() and not Path(entry.name).is_absolute() and '..' not in Path(entry.name).parts
        data = tf.extractfile(entry).read()
        checked[entry.name] = sha(data)
        assert checked[entry.name] == m['files'][entry.name]
        if '/' not in entry.name:
            small[entry.name] = data
assert checked == m['files']
snapshot = p/'scheduler_writer_raw_snapshot'
assert not snapshot.exists()
snapshot.mkdir()
preserved = []
dependencies = ['scheduler_clock_trace_cs1_nop4_y1.sass','scheduler_nop_yield_static_audit.json',
                'scheduler_clock_trace_driver.cpp','run_ablation.py','ceiling_comparison.json']
for name,data in small.items():
    (snapshot/name).write_bytes(data)
    if name in dependencies or not name.endswith(('.py','.json','.cpp','.sass','.log')):
        continue
    dest = p/name
    if dest.exists():
        local = dest.read_bytes()
        assert local == data or local.decode('utf-8').replace('\r\n','\n') == data.decode('utf-8').replace('\r\n','\n'), name
        preserved.append(dict(file=name,raw_sha256=sha(data),canonical_sha256=sha(local)))
    else:
        dest.write_bytes(data)
r = dict(status='PASS',archive_sha256=m['sha256'],raw_members_verified=len(checked),
         small_members_unpacked=len(small),output_bin_files_kept_in_verified_raw_archive=len(checked)-len(small),
         all_verified_before_canonical_copy=True,preserved_local_files=preserved)
(p/'scheduler_writer_local_verification.json').write_text(json.dumps(r,indent=2)+'\n',encoding='utf-8',newline='\n')
print('ALL_RAW_MEMBERS_VERIFIED',len(checked),'SMALL_ARTIFACTS',len(small))
