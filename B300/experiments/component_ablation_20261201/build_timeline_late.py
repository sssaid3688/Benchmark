"""CPU-only later timeline windows; never modify the earlier probe or production."""
import json,shutil,subprocess
from pathlib import Path
from prepare_allhw_exp import CODE_SUFFIXES,sass_sections,function_summary,sha
P=Path(__file__).resolve().parent
base=json.loads((P/'timeline_build/build_manifest.json').read_text())
rec=next(x for x in base['arms'] if x['arm']=='probe_w1')
old=Path(base['work']);new=Path('/tmp/b300_fa_timeline_late_20261201');out=P/'timeline_late_build'
assert not new.exists() and not out.exists();new.mkdir();out.mkdir()
rows=[];cwd='/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8'
for first in [128,1024]:
    arm=f'probe_w1_tile{first}';w=new/arm;w.mkdir()
    for src in (old/'src').rglob('*'):
        if src.is_file() and src.suffix in CODE_SUFFIXES:
            dst=w/'src'/src.relative_to(old/'src');dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dst)
    h=w/'src/timeline_probe.hpp';s=h.read_text();assert s.count('constexpr int kTLFirst = 8;')==1
    h.write_text(s.replace('constexpr int kTLFirst = 8;',f'constexpr int kTLFirst = {first};'))
    for src in old.glob('includes_*.rsp'):(w/src.name).write_text(src.read_text().replace(str(old),str(w)))
    commands={name:[x.replace(str(old),str(w)) for x in rec[name]] for name in ['compile','link']}
    for kind,cmd in commands.items():
        print('CPU_ONLY',arm,kind,flush=True);r=subprocess.run(cmd,cwd=cwd,text=True,capture_output=True)
        (out/f'{arm}.{kind}.log').write_text(r.stdout+r.stderr);assert r.returncode==0,r.stderr[-3000:]
    exe=w/'probe_w1';sass=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(exe)],text=True)
    (out/f'{arm}.sass').write_text(sass)
    rows.append(dict(arm=arm,first_tile=first,count=16,warp_samples=1,executable=str(exe),sha256=sha(exe.read_bytes()),
                     header_sha256=sha(h.read_bytes()),commands=commands,functions={k:function_summary(v) for k,v in sass_sections(sass).items()}))
    (out/'build_manifest.json').write_text(json.dumps(dict(status='COMPILING',arms=rows),indent=2)+'\n')
(out/'build_manifest.json').write_text(json.dumps(dict(status='COMPILED_RUNTIME_PENDING',GPU_launches=0,arms=rows),indent=2)+'\n')
print('LATE_TIMELINE_COMPILED',flush=True)
