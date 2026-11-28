"""Archive completed duty/reuse GPU evidence with exact dependencies."""
from pathlib import Path
import hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest();names=set();dependencies=set()
stems=['fp8_dispatch_duty','fp8_yield_reuse']
for stem,count in zip(stems,[162,72]):
    d=json.loads((p/(stem+'_audit.json')).read_text());assert d['configurations']==count and not d['full_FA_timing_used']
    a=json.loads((p/(stem+'_static_audit.json')).read_text())
    deps={a['driver']}
    for v in a['variants']:deps|={v['filename'],str(Path(v['filename']).with_suffix('.sass'))}
    names|=deps;dependencies|={n for n in deps if not any(n.startswith(s) for s in stems)}
    for f in p.glob(stem+'*'):
        if f.is_file():names.add(f.name)
        elif f.is_dir():names|={x.relative_to(p).as_posix() for x in f.rglob('*') if x.is_file()}
    names|={f'prepare_{stem}.py',f'run_{stem}.py',f'audit_{stem}.py'}
extra_deps={'run_ablation.py','fp8_f2fp_yield_static_audit.json','fp8_fma_duty_driver.cu'}
names|=extra_deps|{'archive_dispatch_coupling.py'};dependencies|=extra_deps
records=[]
for n in sorted(names):
    f=p/n;assert f.is_file() and not f.is_symlink() and f.resolve().is_relative_to(p.resolve())
    b=f.read_bytes();records.append(dict(name=n,bytes=len(b),sha256=sha(b)))
archive=p/'dispatch_coupling_gpu_raw.tar.gz';assert not archive.exists()
with tarfile.open(archive,'w:gz') as t:
    for r in records:t.add(p/r['name'],arcname=r['name'],recursive=False)
m=dict(archive=archive.name,bytes=archive.stat().st_size,sha256=sha(archive.read_bytes()),files=records,
       dependencies=sorted(dependencies),configurations=234,ordinary_launches=4680,
       raw_bytes_before_normalization=True,full_FA_timing_used=False,goal_complete=False)
(p/'dispatch_coupling_gpu_raw_manifest.json').write_text(json.dumps(m,indent=2)+'\n')
print(json.dumps({k:v for k,v in m.items() if k not in ('files','dependencies')}),'FILES',len(records))
