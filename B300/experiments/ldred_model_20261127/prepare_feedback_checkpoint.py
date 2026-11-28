"""Package only this follow-up's owned, reviewable files after raw verification."""
from pathlib import Path
import hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
assert json.loads((p/'mma_grid_ncu_failure_local_verification.json').read_text())['all_raw_members_verified']==16
files=['prepare_mma_grid_ncu.py','run_mma_grid_ncu.py','archive_mma_grid_ncu_failure.py',
       'verify_mma_grid_ncu_failure.py','mma_grid_ncu.cu','mma_grid_ncu.sass',
       'mma_grid_ncu_plan.json','mma_grid_ncu_static_audit.json','mma_grid_ncu_failure.json',
       'mma_grid_ncu_failure_raw_manifest.json','mma_grid_ncu_failure_local_verification.json',
       'audit_feedback_transfer_sufficiency.py','feedback_transfer_sufficiency.json',
       'feedback_return_sensitivity.py','feedback_return_sensitivity.json',
       'FEEDBACK_TRANSFER_AND_BASE_CLOCK.md','THEORETICAL_CEILING.md','CONTINUATION.md',
       'prepare_feedback_checkpoint.py']
hashes={};changes=[]
for name in files:
    f=p/name;b=f.read_bytes();s=b.decode('utf-8');normalized='\n'.join(x.rstrip() for x in s.splitlines()).rstrip()+'\n'
    f.write_bytes(normalized.encode('utf-8'));hashes[name]=sha(f.read_bytes())
    if b!=f.read_bytes():changes.append(dict(name=name,before_sha256=sha(b),after_sha256=hashes[name]))
base='B300/experiments/ldred_model_20261127/'
plan=dict(parent='0bcb2407b761d77e7a42b2825ee9b0db4cad2e7a',
          files={base+n:h for n,h in hashes.items()},normalizations=changes,
          raw_failure_archive_sha256='baf65927efeb5ecf487facb33165cc9d0abaa17c0f932545dc75e0b099ce3cac',
          unchanged_model_sha256={n:sha((p/n).read_bytes()) for n in ['ceiling_comparison.py','ceiling_comparison.json']})
(p/'feedback_checkpoint_plan.json').write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8',newline='\n')
with tarfile.open(p/'feedback_checkpoint_upload.tar.gz','w:gz') as tf:
    for n in files:tf.add(p/n,arcname=base+n,recursive=False)
print('PREPARED_OWNED_FILES',len(files))
