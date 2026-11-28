"""Preserve CPU proof bytes and all graph inputs before canonical formatting."""
from pathlib import Path
import hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
sources=['pipeline_resource_window_cuts.py','pipeline_energetic_windows.py','refine_energetic_structural.py',
         'audit_pipeline_resource_windows.py','pipeline_energetic_closure.py','audit_energetic_closure.py',
         'summarize_pipeline_resource_windows.py','archive_pipeline_resource_windows.py']
outputs=['pipeline_resource_window_cuts.json','pipeline_energetic_windows.json','pipeline_energetic_structural.json',
         'pipeline_energetic_structural_refinement.json','pipeline_resource_windows_audit.json',
         'pipeline_energetic_closure_round1.json','pipeline_energetic_closure_round2.json',
         'pipeline_energetic_closure_audit.json','pipeline_resource_window_certificate.json']
dependencies=['pipeline_cycle_bound.py','pipeline_modulo_solver.py','pipeline_issue_solver.py',
              'dependency_model.py','sass_schedule.py','ldred32.sass','issue_resource_bound.json',
              'pipeline_cycle_ex2_result.json','dispatch_yield_cpu_environment.json']
large=['pipeline_resource_window_cuts.json','pipeline_energetic_windows.json','pipeline_energetic_structural.json',
       'pipeline_energetic_closure_round1.json','pipeline_energetic_closure_round2.json']
records=[]
for name in sorted(set(sources+outputs+dependencies)):
    f=p/name;b=f.read_bytes();records.append(dict(name=name,bytes=len(b),sha256=sha(b)))
archive=p/'pipeline_resource_windows_raw.tar.gz';assert not archive.exists()
with tarfile.open(archive,'w:gz') as t:
    for r in records:t.add(p/r['name'],arcname=r['name'],recursive=False)
with tarfile.open(archive) as t:
    assert {m.name for m in t.getmembers()}=={r['name'] for r in records}
    for r in records:
        b=t.extractfile(r['name']).read();assert len(b)==r['bytes'] and sha(b)==r['sha256']
result=dict(archive=archive.name,bytes=archive.stat().st_size,sha256=sha(archive.read_bytes()),files=records,
            dependencies=dependencies,large_proof_files=large,all_raw_entries_verified=True,
            raw_bytes_before_normalization=True,full_FA_timing_used=False,goal_complete=False)
(p/'pipeline_resource_windows_raw_manifest.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k not in ('files','dependencies','large_proof_files')}))
