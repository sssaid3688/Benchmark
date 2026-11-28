"""Preserve the failed gate prototype; never report its planned sweep as run."""
from pathlib import Path
import hashlib,json,subprocess,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
key='ready_gate_smoke_g1_check_fallthrough'
log=(p/(key+'.log')).read_text()
assert 'BAD PREDICATE i=0 t=0 actual=1 expected=0' in log
assert 'READY_SINGLE_CHECK_ALL_PASS' not in log
assert not (p/'ready_gate_runs.json').exists() and not (p/'ready_gate_training_frozen.json').exists()
apps=subprocess.check_output(['nvidia-smi','--query-compute-apps=pid,process_name,used_memory','--format=csv,noheader'],text=True).strip()
assert not any('ready_gate' in s for s in apps.splitlines())
failure=dict(status='REJECTED before any performance sample: first false-state launch has incorrect predicate',
             launched_variant='g1_check_fallthrough',ordinary_launches_attempted=1,complete_configurations=0,
             valid_performance_samples=0,first_failure=dict(window=0,thread=0,actual=1,expected=0),
             raw_output_bytes=0,full_failed_buffer_not_saved=True,
             reason_for_no_buffer='Host checked predicates before writing its raw output file; only first mismatch was logged.',
             runtime_resource_line=next(s for s in log.splitlines() if s.startswith('REGS=')),
             hypothesis='Moving SEL earlier and removing the compiler spacing may expose an unmodelled predicate/scoreboard constraint; exact cause is not isolated.',
             not_proven=['This failure does not establish the ready-state single-instruction latency.',
                         'No claim that ready L1 is physically impossible: the failed check used an incomplete barrier.',
                         'No claim of a production FA correctness problem.'],
             variants_not_launched=[v['arm'] for v in json.loads((p/'ready_gate_plan.json').read_text())['variants'] if v['arm']!='g1_check_fallthrough'],
             training_plan_not_executed=True,no_implicit_retry=True,full_FA_timing_used=False,gpu_apps_at_archive=apps)
(p/'ready_gate_failure.json').write_text(json.dumps(failure,indent=2)+'\n')
names={'build_ready_gate.py','prepare_ready_gate.py','prepare_ready_gate_rejected_entry.py',
       'run_ready_gate.py','audit_ready_gate.py','archive_ready_gate_failure.py','audit_ready_single.py',
       'run_ablation.py','sass_schedule.py','patch_named_uniform.py','ldred32.sass',
       'ready_single_plan.json','ready_single_training_frozen.json','ready_single_summary.json'}
for f in p.glob('ready_gate_*'):
    if f.is_file() and f.name not in ['ready_gate_failure_raw.tar.gz','ready_gate_failure_raw_manifest.json']:names.add(f.name)
    elif f.is_dir() and f.name.endswith('_outputs'):
        names.update(str(x.relative_to(p)) for x in f.iterdir() if x.is_file())
files={n:sha((p/n).read_bytes()) for n in sorted(names)}
dest=p/'ready_gate_failure_raw.tar.gz';assert not dest.exists()
with tarfile.open(dest,'x:gz') as t:
    for n in sorted(names):t.add(p/n,arcname=n,recursive=False)
with tarfile.open(dest,'r:gz') as t:
    assert set(t.getnames())==names
    for m in t.getmembers():assert sha(t.extractfile(m).read())==files[m.name]
result=dict(status='PASS raw failure archive',archive=dest.name,bytes=dest.stat().st_size,sha256=sha(dest.read_bytes()),
            files=files,all_raw_entries_verified=True,attempted_launches=1,valid_performance_samples=0)
(p/'ready_gate_failure_raw_manifest.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k!='files'},indent=2));print('FILES',len(files))
