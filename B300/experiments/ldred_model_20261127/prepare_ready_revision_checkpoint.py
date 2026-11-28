"""Explicit owned-file checkpoint, preserving GPU and CPU raw archives first."""
from pathlib import Path
import hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
assert json.loads((p/'ready_check_revision_local_verification.json').read_text())['raw_members_verified']==185
assert json.loads((p/'ready_model_revision_raw_manifest.json').read_text())['all_raw_entries_verified']
names=['wait_mode_encoding.cu','wait_mode_encoding.sass','wait_mode_encoding_build.json',
       'ready_wait_mode.cu','prepare_ready_wait_mode.py','run_ready_wait_mode.py','audit_ready_wait_mode.py',
       'ready_wait_test.sass','ready_wait_try.sass','ready_wait_mode_static_audit.json','ready_wait_mode_runs.json',
       'ready_wait_mode_summary.json','ready_wait_mode_pre_gpu_rejection.json',
       'prepare_ready_wait_unroll.py','run_ready_wait_unroll.py','audit_ready_wait_unroll.py',
       'ready_wait_unroll_plan.json','ready_wait_unroll_runs.json','ready_wait_unroll_summary.json',
       'archive_ready_check_revision.py','verify_ready_check_revision.py','ready_check_retraction.json',
       'ready_check_revision_raw_manifest.json','ready_check_revision_local_verification.json',
       'audit_native_register_dependencies.py','native_register_dependency_audit.json','native_register_dependency_ready_relaxed.json',
       'rebuild_ready_relaxed_model.py','pipeline_ready_relaxed_round1.json','pipeline_ready_relaxed_round2.json','pipeline_ready_relaxed_summary.json',
       'ceiling_comparison.py','ceiling_comparison_ready_relaxed.py','ceiling_comparison.json','controller_bound.py','controller_bound.json',
       'READY_CHECK_RECALIBRATION.md','write_ready_corrected_report.py','THEORETICAL_CEILING.md',
       'PIPELINE_RESOURCE_WINDOWS.md','FEEDBACK_TRANSFER_AND_BASE_CLOCK.md','CONTINUATION.md',
       'archive_ready_model_revision.py','ready_model_revision_integration.json','ready_model_revision_raw_manifest.json',
       'prepare_ready_revision_checkpoint.py']
for count in [16,32,128]:names += [f'ready_wait_unroll_{count}.cu',f'ready_wait_unroll_{count}_test.sass',f'ready_wait_unroll_{count}_try.sass']
names += sorted(f.name for f in p.glob('*_before_ready_retraction_20261128.*'))
assert len(set(names))==len(names)
prior_plan=p/'ready_revision_checkpoint_plan.json'
normalization=json.loads(prior_plan.read_text()).get('normalization',[]) if prior_plan.exists() else []
hashes={};base='B300/experiments/ldred_model_20261127/'
for n in names:
    f=p/n;b=f.read_bytes()
    # Preserve exact history/proof/input hashes; only SASS textual dumps need
    # whitespace cleanup, after their raw snapshots have already been verified.
    if n.endswith('.sass'):
        text='\n'.join(s.rstrip() for s in b.decode('utf-8').splitlines()).rstrip()+'\n';f.write_bytes(text.encode('utf-8'))
    if b!=f.read_bytes():normalization.append(dict(file=n,raw_sha256=sha(b),canonical_sha256=sha(f.read_bytes())))
    hashes[base+n]=sha(f.read_bytes())
performance_names=['ablation_summary.json','performance.json','fixed_clock_summary.json']
local_hashes={n:sha((p/n).read_bytes()) for n in performance_names}
semantic_hashes={n:sha(json.dumps(json.loads((p/n).read_bytes()),sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()) for n in performance_names}
# Revalidated local and remote ablation JSON are semantically identical but
# have different pre-existing line endings. Preserve each side's original bytes.
assert semantic_hashes['ablation_summary.json']=='9ee061eea2213906e5eb558d391c476c5a5623e023ec35c569298bd7027f7bca'
remote_hashes=dict(local_hashes,**{'ablation_summary.json':'8ea864400b3f4219a32ec6f18043d98afc95e9352cdcb2d7434cfee9e320cf67'})
plan=dict(parent='d96d3a1b3a08fbc7a4c7fc3cf5d317f32c2a8afe',files=hashes,normalization=normalization,
          unchanged_performance_sha256=remote_hashes,unchanged_performance_local_sha256=local_hashes,
          performance_semantic_json_sha256=semantic_hashes,
          raw_archives={n:sha((p/n).read_bytes()) for n in ['ready_check_revision_raw.tar.gz','ready_model_revision_raw.zip']})
(p/'ready_revision_checkpoint_plan.json').write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8',newline='\n')
with tarfile.open(p/'ready_revision_checkpoint_upload.tar.gz','w:gz') as t:
    for n in names:t.add(p/n,arcname=base+n,recursive=False)
print('READY_REVISION_CHECKPOINT_FILES',len(names))
