"""Preserve the new CPU proofs and correction before text canonicalization."""
from pathlib import Path
import hashlib,json,zipfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
current=json.loads((p/'ceiling_comparison.json').read_text());old=json.loads((p/'ceiling_comparison_before_ready_retraction_20261128.json').read_text())
assert current['model']['conditional_combined_bound_cycles']==786 and current['model']['ready_check_cycles_used']==0
assert not current['model']['old61_dependent_constraints_reused']
assert [(r['h'],r['s'],r['observed_pflops']) for r in current['main_performance_comparison']]==[(r['h'],r['s'],r['observed_pflops']) for r in old['main_performance_comparison']]
assert current['base_clock_diagnostic']['observed_pflops']==old['base_clock_diagnostic']['observed_pflops']
assert current['base_clock_diagnostic']['observed_best_ms']==old['base_clock_diagnostic']['observed_best_ms']
summary=json.loads((p/'pipeline_ready_relaxed_summary.json').read_text());assert sum(r['cuts'] for r in summary['rounds'])==39612
integration=dict(status='PASS',old_ready61_withdrawn=True,new_ready_parameter_accepted=False,current_bound=786,
                 main_FA_measurements_unchanged=True,base_FA_measurements_unchanged=True,
                 previous_cuts_reused=False,fresh_cut_work_proofs_checked=39612,
                 current_json_sha256=sha((p/'ceiling_comparison.json').read_bytes()),
                 previous_json_sha256=sha((p/'ceiling_comparison_before_ready_retraction_20261128.json').read_bytes()))
(p/'ready_model_revision_integration.json').write_text(json.dumps(integration,indent=2)+'\n',encoding='utf-8',newline='\n')
names=['archive_ready_model_revision.py','audit_native_register_dependencies.py','native_register_dependency_audit.json',
       'native_register_dependency_ready_relaxed.json','rebuild_ready_relaxed_model.py','pipeline_ready_relaxed_round1.json',
       'pipeline_ready_relaxed_round2.json','pipeline_ready_relaxed_summary.json','pipeline_cycle_bound.py','pipeline_energetic_closure.py',
       'pipeline_energetic_windows.py','pipeline_modulo_solver.py','extend_pipeline_energetic_closure.py','pipeline_resource_window_cuts.py',
       'dependency_model.py','sass_schedule.py','ldred32.sass','pipeline_energetic_structural.json','issue_resource_bound.json',
       'ready_check_retraction.json','ready_wait_unroll_summary.json','ceiling_comparison.py','ceiling_comparison_ready_relaxed.py',
       'ceiling_comparison.json','controller_bound.py','controller_bound.json','READY_CHECK_RECALIBRATION.md',
       'write_ready_corrected_report.py','THEORETICAL_CEILING.md','ready_model_revision_integration.json']
names += [f.name for f in p.glob('*_before_ready_retraction_20261128.*')]
archive=p/'ready_model_revision_raw.zip';assert not archive.exists();hashes={n:sha((p/n).read_bytes()) for n in names}
with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for n in names:z.write(p/n,n)
with zipfile.ZipFile(archive) as z:assert {n:sha(z.read(n)) for n in z.namelist()}==hashes
r=dict(status='PASS',archive=archive.name,bytes=archive.stat().st_size,sha256=sha(archive.read_bytes()),files=hashes,
       all_raw_entries_verified=True)
(p/'ready_model_revision_raw_manifest.json').write_text(json.dumps(r,indent=2)+'\n',encoding='utf-8',newline='\n')
print('READY_MODEL_RAW_VERIFIED',len(names),r['bytes'],r['sha256'])
