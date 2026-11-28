"""Preserve all raw address tests before canonicalization or model adoption."""
from pathlib import Path
import hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
validation=json.loads((p/'ready_address38_validation.json').read_text())
assert validation['all_raw_bytes_verified'] and validation['total_launches']==3360
names={'archive_ready_address.py','audit_ready_address38.py','freeze_vector_candidate38.py',
       'create_ready_mixed_probe.py','audit_ready_address38_before_key_fix.py','audit_ready_single.py','run_ablation.py',
       'ready_single_check.cu','ready_single_check_source','ready_single_check_source.sass',
       'ready_result_summary.json','ready_address38_validation.json'}
prefixes=('ready_mixed_','ready_vector_','build_ready_mixed','build_ready_vector','prepare_ready_mixed','prepare_ready_vector',
          'run_ready_mixed','run_ready_vector','audit_ready_mixed','audit_ready_vector')
for f in p.iterdir():
    if not f.name.startswith(prefixes):continue
    if f.is_file():names.add(f.name)
    elif f.is_dir() and f.name.endswith('_outputs'):names.update(str(x.relative_to(p)) for x in f.iterdir() if x.is_file())
files={n:sha((p/n).read_bytes()) for n in sorted(names)}
for name in ['ready_mixed_summary.json','ready_vector_v2_summary.json','ready_mixed_heldout_summary.json']:
    for n,h in json.loads((p/name).read_text())['raw_sha256'].items():assert files[n]==h
dest=p/'ready_address_raw.tar.gz';assert not dest.exists()
with tarfile.open(dest,'x:gz') as t:
    for n in sorted(names):t.add(p/n,arcname=n,recursive=False)
with tarfile.open(dest,'r:gz') as t:
    assert set(t.getnames())==names
    for m in t.getmembers():assert sha(t.extractfile(m).read())==files[m.name]
record=dict(status='PASS complete raw address archive',archive=dest.name,bytes=dest.stat().st_size,
            sha256=sha(dest.read_bytes()),files=files,all_entries_verified=True,ordinary_launches=3360,
            optimized_vector_v1='COMPILE ONLY; identity shuffle optimized to uniform; never launched',
            full_FA_timing_used=False,SourceCounters=False,globaltimer=False)
(p/'ready_address_raw_manifest.json').write_text(json.dumps(record,indent=2)+'\n')
print(json.dumps({k:v for k,v in record.items() if k!='files'},indent=2));print('FILES',len(names))
