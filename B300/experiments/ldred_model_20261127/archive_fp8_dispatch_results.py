"""Snapshot only the completed source/yield controls and their exact inputs."""
from pathlib import Path
import hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
stems=['fp8_fma_source_swap','fp8_nop_yield','fp8_f2fp_yield']
names=set();dependencies=set()
for stem,count in zip(stems,[288,90,72]):
    a=json.loads((p/(stem+'_audit.json')).read_text());assert a['configurations']==count
    assert a['all_equivalent_output_bytes_identical'] and not a['full_FA_timing_used']
    static=json.loads((p/(stem+'_static_audit.json')).read_text())
    deps={static['driver']}
    for v in static['variants']:
        deps.add(v['filename']);deps.add(str(Path(v['filename']).with_suffix('.sass')))
    dependencies|={n for n in deps if not any(n.startswith(s) for s in stems)}
    names|=deps
    for f in p.glob(stem+'*'):
        if f.is_dir():
            for child in f.rglob('*'):
                if child.is_file():names.add(child.relative_to(p).as_posix())
        elif f.is_file():names.add(f.name)
    names|={f'prepare_{stem}.py',f'run_{stem}.py'}
names|={'audit_fp8_dispatch_controls.py','continue_fp8_dispatch_controls.py',
        'fp8_dispatch_controls_workflow.json','archive_fp8_dispatch_results.py','run_ablation.py'}
dependencies.add('run_ablation.py')
records=[]
for name in sorted(names):
    f=p/name;assert f.is_file() and not f.is_symlink() and f.resolve().is_relative_to(p.resolve())
    b=f.read_bytes();records.append(dict(name=name,bytes=len(b),sha256=sha(b)))
archive=p/'fp8_dispatch_results_raw.tar.gz';assert not archive.exists()
with tarfile.open(archive,'w:gz') as t:
    for r in records:t.add(p/r['name'],arcname=r['name'],recursive=False)
result=dict(archive=archive.name,bytes=archive.stat().st_size,sha256=sha(archive.read_bytes()),
            files=records,dependencies=sorted(dependencies),configurations=450,ordinary_launches=9000,
            raw_bytes_before_normalization=True,full_FA_timing_used=False,goal_complete=False)
(p/'fp8_dispatch_results_raw_manifest.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k not in ('files','dependencies')}),'FILES',len(records))
