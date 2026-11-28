"""Archive raw experiment bytes before any canonical-text normalization."""
from pathlib import Path
import hashlib,json,subprocess,tarfile
p=Path(__file__).resolve().parent
sha=lambda b:hashlib.sha256(b).hexdigest()
assert json.loads((p/'native_reuse_result_audit.json').read_text())['status']=='PASS'
head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=p,text=True).strip()
assert head=='5a9daf3296b4f9fb6c0478890ea6a3110d3716f7'
archive=p/'native_reuse_control_raw.tar.gz';manifest=p/'native_reuse_control_raw_manifest.json'
assert not archive.exists() and not manifest.exists()
files={f.name:f for f in p.glob('native_reuse_*') if f.is_file()}
for n in ['prepare_native_reuse_control.py','run_native_reuse_control.py','continue_native_reuse_ncu.py',
          'audit_native_reuse_control.py','audit_native_wait_samples.py','archive_native_reuse_control.py',
          'native_wait_samples_audit.json','ncu_model_instruction_source.csv','ldred32.sass','binary_audit.json',
          'run_ablation.py','ceiling_comparison.json','ceiling_comparison.py']:
    files[n]=p/n
hashes={n:sha(f.read_bytes()) for n,f in sorted(files.items())}
with tarfile.open(archive,'w:gz') as tf:
    for n,f in sorted(files.items()):tf.add(f,arcname=n,recursive=False)
with tarfile.open(archive,'r:gz') as tf:
    assert {m.name:sha(tf.extractfile(m).read()) for m in tf.getmembers()}==hashes
result=dict(parent=head,archive=archive.name,bytes=archive.stat().st_size,sha256=sha(archive.read_bytes()),
            files=hashes,raw_before_normalization=True,
            final_gpu_apps=subprocess.check_output(['nvidia-smi','--query-compute-apps=pid,process_name','--format=csv,noheader'],text=True))
manifest.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k!='files'},indent=2));print('files',len(files))
