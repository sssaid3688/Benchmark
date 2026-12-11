"""Verify the CPU-only candidate snapshot; this is not a GPU result."""
from pathlib import Path
import hashlib,json,shutil,tarfile
P=Path(__file__).resolve().parent;base='lp_qk1_wait_cpu_stage_v1';out=P/base
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
r=json.loads((P/(base+'.json')).read_text());archive=P/(base+'.tar.gz')
assert sha(archive)==r['archive_sha256']=='554b972c673014c9583bbb53ea9f9299d74846423c5de3fc7faa77f8b65bde6e'
assert not out.exists();out.mkdir()
with tarfile.open(archive,'r:gz') as tar:
    for m in tar.getmembers():assert m.isfile() and (out/m.name).resolve().is_relative_to(out.resolve())
    tar.extractall(out,filter='data')
assert sha(out/'manifest.json')==r['manifest_sha256']
m=json.loads((out/'manifest.json').read_text());assert len(m['files'])==r['files']==219
for name,v in m['files'].items():
    f=out/name;assert f.stat().st_size==v['bytes'] and sha(f)==v['sha256']
for name,v in m['files'].items():
    f=P/name;assert f.resolve().is_relative_to(P.resolve());f.parent.mkdir(parents=True,exist_ok=True)
    if f.exists():assert sha(f)==v['sha256'],('existing_source_different',name)
    else:shutil.copyfile(out/name,f)
result=dict(status='PASS_219_CPU_STAGE_FILES_NOT_GPU_VALIDATION',files=219,archive_sha256=sha(archive),manifest_sha256=sha(out/'manifest.json'))
(P/(base+'.local_verification.json')).write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
