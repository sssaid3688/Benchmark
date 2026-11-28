"""Raw single-check experiment archive, including prototypes and every output."""
from pathlib import Path
import hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
summary=json.loads((p/'ready_single_summary.json').read_text())
assert summary['all_outputs_and_timestamps_verified'] and summary['ordinary_launches']==1492
names={'ready_single_check.cu','ready_single_uniform.cu','ready_single_driver.cu',
       'build_ready_single_check.py','build_ready_single_uniform.py','build_ready_single_driver.py',
       'prepare_ready_single_pairs.py','run_ready_single.py','audit_ready_single.py',
       'archive_ready_single_probe.py','run_ablation.py','sass_schedule.py',
       'wait_mode_encoding.sass','wait_mode_encoding.cubin','ldred32.sass'}
for f in p.glob('ready_single_*'):
    if f.is_file() and f.name not in ['ready_single_probe_raw.tar.gz','ready_single_probe_raw_manifest.json']:
        names.add(f.name)
    elif f.is_dir() and f.name.endswith('_outputs'):
        names.update(str(x.relative_to(p)) for x in f.iterdir() if x.is_file())
files={n:sha((p/n).read_bytes()) for n in sorted(names)}
for n,digest in summary['raw_sha256'].items():assert files[n]==digest
dest=p/'ready_single_probe_raw.tar.gz';assert not dest.exists()
with tarfile.open(dest,'x:gz') as t:
    for n in sorted(names):t.add(p/n,arcname=n,recursive=False)
with tarfile.open(dest,'r:gz') as t:
    assert set(t.getnames())==names
    for member in t.getmembers():assert sha(t.extractfile(member).read())==files[member.name]
result=dict(status='PASS',archive=dest.name,bytes=dest.stat().st_size,sha256=sha(dest.read_bytes()),
            files=files,all_raw_entries_verified=True,original_bytes_before_canonicalization=True,
            launches=1492,full_FA_timing_used=False,SourceCounters=False,globaltimer=False)
(p/'ready_single_probe_raw_manifest.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k!='files'},indent=2));print('FILES',len(files))
