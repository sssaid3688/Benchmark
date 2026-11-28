"""Preserve fixed-point and rejection evidence before formatting."""
from pathlib import Path
import hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
owned=['extend_pipeline_energetic_closure.py','audit_closure_fixed_point.py','pipeline_energetic_closure_round3.json',
       'pipeline_closure_extension_summary.json','pipeline_closure_fixed_point_audit.json',
       'reject_one_cycle_only_yield.py','one_cycle_only_yield_rejection.json',
       'dispatch_coupling_references.json','archive_dispatch_coupling_cpu.py']
deps=['pipeline_energetic_structural.json','pipeline_energetic_closure_round1.json','pipeline_energetic_closure_round2.json',
      'pipeline_resource_window_certificate.json','pipeline_cycle_ex2_result.json','pipeline_energetic_closure.py',
      'pipeline_energetic_windows.py','pipeline_resource_window_cuts.py','pipeline_cycle_bound.py',
      'pipeline_modulo_solver.py','pipeline_issue_solver.py','dependency_model.py','sass_schedule.py','ldred32.sass',
      'issue_resource_bound.json','dispatch_yield_candidate.py','dispatch_yield_cpu_environment.json',
      'fp8_f2fp_yield_audit.json','fp8_f2fp_yield_static_audit.json',
      'fp8_f2fp_yield_all_raw1.cubin','fp8_f2fp_yield_all_raw0.cubin',
      'fp8_f2fp_yield_all_raw1.sass','fp8_f2fp_yield_all_raw0.sass']
records=[]
for name in sorted(set(owned+deps)):
    f=p/name;b=f.read_bytes();records.append(dict(name=name,bytes=len(b),sha256=sha(b)))
archive=p/'dispatch_coupling_cpu_raw.tar.gz';assert not archive.exists()
with tarfile.open(archive,'w:gz') as t:
    for r in records:t.add(p/r['name'],arcname=r['name'],recursive=False)
with tarfile.open(archive) as t:
    assert {x.name for x in t.getmembers()}=={r['name'] for r in records}
    for r in records:
        b=t.extractfile(r['name']).read();assert len(b)==r['bytes'] and sha(b)==r['sha256']
m=dict(archive=archive.name,bytes=archive.stat().st_size,sha256=sha(archive.read_bytes()),files=records,dependencies=deps,
       raw_bytes_before_normalization=True,all_raw_entries_verified=True,full_FA_timing_used=False,goal_complete=False)
(p/'dispatch_coupling_cpu_raw_manifest.json').write_text(json.dumps(m,indent=2)+'\n')
print(json.dumps({k:v for k,v in m.items() if k not in ('files','dependencies')}),'FILES',len(records))
