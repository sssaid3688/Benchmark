"""Package explicit owned files only, after all raw evidence was verified."""
from pathlib import Path
import hashlib,io,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
assert json.loads((p/'ready_address_local_verification.json').read_text())['all_raw_bytes_verified']
assert json.loads((p/'address_ready_integration.json').read_text())['status'].startswith('PASS')
prefixes=('ready_mixed_','ready_vector_','build_ready_mixed','build_ready_vector','prepare_ready_mixed','prepare_ready_vector',
          'run_ready_mixed','run_ready_vector','audit_ready_mixed','audit_ready_vector','pipeline_address_ready_')
names={f.name for f in p.iterdir() if f.is_file() and f.name.startswith(prefixes) and f.suffix in ['.py','.cu','.json','.sass']}
names.update(['create_ready_mixed_probe.py','freeze_vector_candidate38.py','audit_ready_address38.py','audit_ready_address38_before_key_fix.py',
              'archive_ready_address.py','ready_address38_validation.json','ready_address_local_verification.json','ready_address_raw_xz_manifest.json',
              'ready_address_graph.py','extend_address_ready_closure.py','audit_address_ready_fixed_point.py','integrate_address_ready.py',
              'address_ready_integration.json','address_ready_model_raw_manifest.json','write_address_ready_reports.py',
              'THEORETICAL_CEILING.md','READY_ADDRESS_CALIBRATION.md','READY_SINGLE_CHECK_NEXT.md','CONTINUATION.md',
              'ceiling_comparison.py','ceiling_comparison_address_ready.py','ceiling_comparison.json',
              'prepare_address_checkpoint.py','commit_address_checkpoint.py','address_ready_continuation.md',
              'whole_kernel_triage.py','whole_kernel_triage.json','WHOLE_KERNEL_TRIAGE.md',
              'whole_kernel_build_provenance.json','whole_kernel_diagnostic_plan.json','run_whole_kernel_diagnostics.py',
              'whole_kernel_diagnostic_failure.json','whole_kernel_diagnostic_failure_raw_manifest.json','whole_kernel_diagnostic_failure_local_verification.json'])
normalization=[]
for n in sorted(names):
    if not n.endswith('.sass'):continue
    raw=(p/'ready_address_raw_snapshot'/n).read_bytes()
    canonical=('\n'.join(s.rstrip() for s in raw.decode().splitlines()).rstrip()+'\n').encode()
    normalization.append(dict(file=n,raw_sha256=sha(raw),canonical_sha256=sha(canonical)))
    (p/n).write_bytes(canonical)
nf='ready_address_sass_normalization.json'
(p/nf).write_text(json.dumps(dict(status='PASS after raw verification',files=normalization),indent=2)+'\n',encoding='utf-8',newline='\n')
names.add(nf)
names.add('address_ready_text_normalization.json')
parent=json.loads((p/'uniform_ready_checkpoint_commit.json').read_text());assert parent['status']=='PASS'
model=json.loads((p/'ceiling_comparison.json').read_text())['model']
plan=dict(parent=parent['commit'],files={'B300/experiments/ldred_model_20261127/'+n:sha((p/n).read_bytes()) for n in sorted(names)},
          prior_staged_files=json.loads((p/'address_ready_checkpoint_plan.json.before_text_normalization').read_text())['files'],
          remote_performance_sha256=parent['unchanged_performance_sha256'],
          raw_archives={n:sha((p/n).read_bytes()) for n in ['ready_address_raw.tar.xz','address_ready_model_raw.zip','whole_kernel_diagnostic_failure_raw.tar.xz']},
          current_ready=dict(uniform=36,vector_mixed=38),bound=model['conditional_combined_bound_cycles'],
          current_graph_exact=model['address_ready_graph_exact'],ready_calibration_jobs_terminal=True,whole_kernel_diagnostic_state='TERMINAL1 preparation failure; zero valid new profiles; no retry',full_FA_runtime_used_for_model=False)
plan['raw_archives']['address_ready_text_raw.zip']=sha((p/'address_ready_text_raw.zip').read_bytes())
f=p/'address_ready_checkpoint_plan.json';assert not f.exists();f.write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8',newline='\n')
items={n:(p/n).read_bytes() for n in names};items[f.name]=f.read_bytes();items['address_ready_model_raw.zip']=(p/'address_ready_model_raw.zip').read_bytes()
items['address_ready_text_raw.zip']=(p/'address_ready_text_raw.zip').read_bytes()
dest=p/'address_ready_checkpoint_upload.tar.xz';assert not dest.exists()
with tarfile.open(dest,'x:xz',preset=6) as t:
    for n,b in items.items():
        info=tarfile.TarInfo(n);info.size=len(b);info.mode=0o644;t.addfile(info,io.BytesIO(b))
with tarfile.open(dest,'r:xz') as t:
    assert set(t.getnames())==set(items)
    for n,b in items.items():assert t.extractfile(n).read()==b
print(json.dumps(dict(status='PASS package',files=len(names),sass_files=len(normalization),archive=dest.name,bytes=dest.stat().st_size,sha256=sha(dest.read_bytes())),indent=2))
