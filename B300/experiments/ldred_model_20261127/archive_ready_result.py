"""Archive corrected-spacing calibration and its failed/successful controls."""
from pathlib import Path
import hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
d=json.loads((p/'ready_result_summary.json').read_text())
assert d['ordinary_launches']==1024 and d['all_raw_bytes_and_timestamps_verified']
spacing=json.loads((p/'ready_spacing_results.json').read_text())
assert [r['delay'] for r in spacing['results']]==[2,3] and all(r['pass_all_outputs'] for r in spacing['results'])
phase_log=(p/'ready_phase_stable_smoke.log').read_text()
assert 'BAD PREDICATE i=0 t=0 actual=1 expected=0' in phase_log
assert not (p/'ready_phase_smoke_result.json').exists()
control=dict(status='Phase-source-only change failed; only producer spacing2/3 restored both smoke states',
             stable_phase_attempted_launches=1,stable_phase_first_failure='i0/t0 actual1 expected0 in incomplete state',
             stable_phase_full_buffer_saved=False,spacing_attempted_launches=4,spacing_full_outputs_verified=True,
             ready_smoke_spans=[dict(delay=r['delay'],span=c['median']) for r in spacing['results'] for c in r['configs'] if c['complete']==1],
             incomplete_smoke_spans=[dict(delay=r['delay'],span=c['median']) for r in spacing['results'] for c in r['configs'] if c['complete']==0],
             conclusion='Phase-source change alone was insufficient. Producer spacing is causally relevant in this tested scaffold; no universal scoreboard activation rule established.',
             new_hardware_parameter_from_smoke=False,full_FA_timing_used=False)
(p/'ready_result_control_review.json').write_text(json.dumps(control,indent=2)+'\n')
names={'build_ready_result.py','prepare_ready_result.py','run_ready_result.py','audit_ready_result.py','archive_ready_result.py',
       'prepare_ready_phase_control.py','run_ready_phase_control.py','audit_ready_single.py','run_ablation.py','sass_schedule.py',
       'ready_single_driver_source.sass','ready_single_plan.json','ready_single_training_frozen.json',
       'ready_gate_g1_check_fallthrough','ready_gate_g1_check_fallthrough.sass','ready_gate_plan.json'}
for prefix in ['ready_result_','ready_phase_','ready_spacing_']:
    for f in p.glob(prefix+'*'):
        if f.is_file() and f.name not in ['ready_result_raw.tar.gz','ready_result_raw_manifest.json']:names.add(f.name)
        elif f.is_dir() and f.name.endswith('_outputs'):
            names.update(str(x.relative_to(p)) for x in f.iterdir() if x.is_file())
files={n:sha((p/n).read_bytes()) for n in sorted(names)}
for n,h in d['raw_sha256'].items():assert files[n]==h
for r in spacing['results']:
    for n,h in r['raw_sha256'].items():assert files[n]==h
dest=p/'ready_result_raw.tar.gz';assert not dest.exists()
with tarfile.open(dest,'x:gz') as t:
    for n in sorted(names):t.add(p/n,arcname=n,recursive=False)
with tarfile.open(dest,'r:gz') as t:
    assert set(t.getnames())==names
    for m in t.getmembers():assert sha(t.extractfile(m).read())==files[m.name]
result=dict(status='PASS raw result/control archive',archive=dest.name,bytes=dest.stat().st_size,sha256=sha(dest.read_bytes()),
            files=files,all_raw_entries_verified=True,calibration_launches=1024,spacing_smoke_launches=4,
            phase_failed_launches=1,full_FA_timing_used=False,SourceCounters=False,globaltimer=False)
(p/'ready_result_raw_manifest.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k!='files'},indent=2));print('FILES',len(files))
