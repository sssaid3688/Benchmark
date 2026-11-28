"""Explicitly collect this experiment's sources/proofs after raw verification."""
from pathlib import Path
import hashlib,io,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
for n in ['ready_single_local_verification.json','ready_gate_failure_local_verification.json','ready_result_local_verification.json']:
    assert json.loads((p/n).read_text())['all_raw_bytes_verified']
prefixes=('ready_single_','build_ready_single_','prepare_ready_single_','run_ready_single','audit_ready_single','archive_ready_single_',
          'ready_gate_','build_ready_gate','prepare_ready_gate','run_ready_gate','audit_ready_gate','archive_ready_gate_',
          'ready_phase_','prepare_ready_phase_','run_ready_phase_',
          'ready_spacing_','ready_result_','build_ready_result','prepare_ready_result','run_ready_result','audit_ready_result','archive_ready_result')
names={f.name for f in p.iterdir() if f.is_file() and f.name.startswith(prefixes) and f.suffix in ['.py','.cu','.json','.sass']}
names.update(['CONTINUATION.md','THEORETICAL_CEILING.md','READY_RESULT_CALIBRATION.md','READY_SINGLE_CHECK_NEXT.md',
              'ceiling_comparison.py','ceiling_comparison_uniform_ready.py','ceiling_comparison.json',
              'controller_bound.py','controller_bound.json','audit_native_ready_spacing.py','native_ready_spacing_audit.json',
              'extend_uniform_ready_model.py','pipeline_uniform_ready_extension.json','integrate_uniform_ready_result.py',
              'uniform_ready_integration.json','uniform_ready_model_raw_manifest.json','write_uniform_ready_reports.py',
              'prepare_uniform_ready_checkpoint.py'])
normalization=[]
for name in sorted(names):
    if not name.endswith('.sass'):continue
    snapshots=[p/folder/name for folder in ['ready_single_probe_raw_snapshot','ready_gate_failure_raw_snapshot','ready_result_raw_snapshot'] if (p/folder/name).exists()]
    assert snapshots,name
    raw=snapshots[0].read_bytes();assert all(f.read_bytes()==raw for f in snapshots)
    canonical=('\n'.join(s.rstrip() for s in raw.decode().splitlines()).rstrip()+'\n').encode()
    normalization.append(dict(file=name,raw_sha256=sha(raw),canonical_sha256=sha(canonical)))
    (p/name).write_bytes(canonical)
nf='uniform_ready_sass_normalization.json'
(p/nf).write_text(json.dumps(dict(status='PASS normalization only after all raw archives verified',files=normalization),indent=2)+'\n',encoding='utf-8',newline='\n')
names.add(nf)
parent=json.loads((p/'ready_closure_checkpoint_commit.json').read_text());assert parent['status']=='PASS'
model=json.loads((p/'ceiling_comparison.json').read_text())['model']
assert model['conditional_combined_bound_cycles']==786 and model['ready_check_cycles_used']==dict(uniform=36,vector_or_mixed=0)
archives={n:sha((p/n).read_bytes()) for n in ['ready_single_probe_raw.tar.gz','ready_gate_failure_raw.tar.gz','ready_result_raw.tar.gz','uniform_ready_model_raw.zip']}
plan=dict(parent=parent['commit'],files={'B300/experiments/ldred_model_20261127/'+n:sha((p/n).read_bytes()) for n in sorted(names)},
          remote_performance_sha256=parent['unchanged_performance_sha256'],raw_archives=archives,
          current_uniform_ready=36,current_vector_ready_relaxation=0,current_bound=786,
          GPU_jobs_terminal=True,full_FA_runtime_used_for_model=False)
f=p/'uniform_ready_checkpoint_plan.json';f.write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8',newline='\n')
items={n:(p/n).read_bytes() for n in names};items[f.name]=f.read_bytes()
# GPU archives already exist on the server; upload the new local CPU archive.
items['uniform_ready_model_raw.zip']=(p/'uniform_ready_model_raw.zip').read_bytes()
dest=p/'uniform_ready_checkpoint_upload.tar.gz'
with tarfile.open(dest,'w:gz') as t:
    for n,b in items.items():
        info=tarfile.TarInfo(n);info.size=len(b);info.mode=0o644;t.addfile(info,io.BytesIO(b))
with tarfile.open(dest,'r:gz') as t:
    assert set(t.getnames())==set(items)
    for n,b in items.items():assert t.extractfile(n).read()==b
print(json.dumps(dict(status='PASS',files=len(names),sass_files=len(normalization),archive=dest.name,bytes=dest.stat().st_size,sha256=sha(dest.read_bytes())),indent=2))
