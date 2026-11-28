"""Preserve raw evidence and executable artifacts before local synchronization."""
from pathlib import Path
import hashlib,json,tarfile
P=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
assert json.loads((P/'loader_register_completion.json').read_text())['status']=='complete'
assert not (P/'whole_kernel_recovery_runs.json').exists(),'Updated user scope: recovery profiling was not launched'
names=['build_loader_register_control.py','audit_loader_register_control.py','prepare_loader_schedule_control.py',
       'run_loader_register_control.py','summarize_loader_register_control.py','continue_whole_kernel_diagnostics.py',
       'summarize_whole_kernel_recovery.py','archive_whole_kernel_controls.py','run_ablation.py',
       'LOADER_REGISTER_CONTROL.md','B300_MXFP8_FA_实验总结_20261128.md','experiment_summary_scope.json']
paths={n:P/n for n in names}
for pattern in ['loader_*','whole_kernel_recovery*','whole_kernel_jitallowed*']:
    for f in P.glob(pattern):
        if f.is_file():paths[f.name]=f
work=Path('/tmp/b300_fa_loader_register_20261128')
for f in work.glob('loader_register_r*'):
    if f.is_file() and f.suffix!='.o':paths['executables/'+f.name]=f
for f in (work/'src').rglob('*'):
    if f.is_file():paths['source/'+f.relative_to(work/'src').as_posix()]=f
manifest=dict(status='Completed raw experimental evidence snapshot',
              files=[dict(name=n,size=f.stat().st_size,sha256=sha(f.read_bytes())) for n,f in sorted(paths.items())])
dest=P/'whole_kernel_controls_raw.tar.xz';assert not dest.exists()
with tarfile.open(dest,'w:xz',preset=6) as tf:
    for n,f in sorted(paths.items()):tf.add(f,arcname=n,recursive=False)
with tarfile.open(dest,'r:xz') as tf:
    for item in manifest['files']:
        b=tf.extractfile(item['name']).read();assert len(b)==item['size'] and sha(b)==item['sha256']
manifest.update(archive=dest.name,archive_size=dest.stat().st_size,archive_sha256=sha(dest.read_bytes()))
(P/'whole_kernel_controls_raw_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
print('ARCHIVE_VERIFIED',len(paths),manifest['archive_size'],manifest['archive_sha256'])
