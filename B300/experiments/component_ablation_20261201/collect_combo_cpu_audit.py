import json, subprocess, tarfile
from pathlib import Path
import prepare_allhw_exp as c
from prepare_softmax_bypass import role_counts
P=Path(__file__).resolve().parent
out=P/'combo_timeline_cpu_audit_inputs'
out.mkdir(exist_ok=True)
m=json.loads((P/'combo_timeline_build/build_manifest.json').read_text())
rows=[]
for a in m['arms']:
    exe=Path(a['work_dir'])/Path(a['parent_executable']).name
    if not exe.exists(): continue
    for name,path in [(a['arm'],exe),(a['parent_arm'],Path(a['parent_executable']))]:
        dest=out/(name+'.selected.sass')
        full=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(path)],text=True)
        fs=c.sass_sections(full)
        selected={n:xs for n,xs in fs.items() if 'Sm100FmhaFwdMainloopTmaWarpspecializedMxfp8' in n and 'VariableLength' not in n and ('NoMask' in n or 'ResidualMask' in n)}
        dest.write_text('\n'.join('Function :'+block for block in full.split('Function :')[1:] if block.splitlines()[0].strip() in selected))
        rows.append(dict(arm=name,executable=str(path),sha256=c.sha(path.read_bytes()),functions={n:dict(**c.function_summary(xs),role_counts=role_counts(xs)) for n,xs in fs.items()}))
(out/'manifest.json').write_text(json.dumps(dict(build=m,arms=rows),indent=2)+'\n')
with tarfile.open(P/'combo_timeline_cpu_audit_inputs.tar.xz','w:xz') as t:
    for p in out.iterdir():t.add(p,arcname=p.name)
print(json.dumps([dict(arm=r['arm'],functions=[dict(name=n,counts=f['role_counts']) for n,f in r['functions'].items() if 'Sm100FmhaFwdMainloopTmaWarpspecializedMxfp8' in n]) for r in rows]))
