"""Compile isolated timeline overlay with exact native recipe; no GPU launches."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from prepare_allhw_exp import sass_sections,device_words,function_summary,CODE_SUFFIXES

P=Path(__file__).resolve().parent
def sha(b):return hashlib.sha256(b).hexdigest()
def save(p,x):p.write_text(json.dumps(x,indent=2)+'\n')

def main():
    m=json.loads((P/'allhw_exp_build_v2/build_manifest.json').read_text())
    a=next(x for x in m['arms'] if x['arm']=='native_rebuild')
    old=Path(m['work_dir']); work=Path('/tmp/b300_fa_timeline_20261201')
    out=P/'timeline_build'; overlay=P/'timeline_overlay'
    assert not work.exists() and not out.exists() and not overlay.exists()
    subprocess.run([sys.executable,str(P/'prepare_timeline.py'),'--out-dir',str(overlay)],check=True)
    work.mkdir();out.mkdir()
    for src in (old/'src').rglob('*'):
        if src.is_file() and src.suffix in CODE_SUFFIXES:
            dst=work/'src'/src.relative_to(old/'src');dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dst)
    for src in overlay.rglob('*'):
        if src.is_file() and src.suffix in CODE_SUFFIXES:
            dst=work/'src'/src.relative_to(overlay);dst.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dst)
    for src in old.glob('includes_*.rsp'):
        (work/src.name).write_text(src.read_text().replace(str(old),str(work)))
    rootbuild=Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8')
    cu='/usr/local/cuda/bin/cuobjdump'
    orig=sass_sections(subprocess.check_output([cu,'--dump-sass',m['baseline_executable']],text=True))
    rows=[]
    for arm,instrumented in [('disabled',False),('probe_w1',True)]:
        def transform(cmd):return [s.replace(str(old),str(work)).replace('native_rebuild',arm) for s in cmd]
        cc=transform(a['compile_command']);ld=transform(a['link_command'])
        if instrumented:cc.insert(1,'-DMXFP8_TIMELINE_PROBE')
        for kind,cmd in [('compile',cc),('link',ld)]:
            print('CPU_ONLY',arm,kind,flush=True)
            r=subprocess.run(cmd,cwd=rootbuild,text=True,capture_output=True)
            (out/f'{arm}.{kind}.log').write_text(r.stdout+r.stderr)
            assert r.returncode==0,r.stderr[-4000:]
        exe=work/arm;sass=subprocess.check_output([cu,'--dump-sass',str(exe)],text=True)
        (out/f'{arm}.sass').write_text(sass);actual=sass_sections(sass)
        resources=subprocess.check_output([cu,'--dump-resource-usage',str(exe)],text=True)
        (out/f'{arm}.resources').write_text(resources)
        same=set(actual)==set(orig) and all(device_words(actual[k])==device_words(orig[k]) for k in orig)
        if not instrumented:assert same,'Disabled overlay must exactly reproduce all native device function words'
        row=dict(arm=arm,executable=str(exe),sha256=sha(exe.read_bytes()),compile=cc,link=ld,
                 native_all_functions_identical=same,functions={k:function_summary(v) for k,v in actual.items()})
        rows.append(row);save(out/'build_manifest.json',dict(status='COMPILING',arms=rows))
    save(out/'build_manifest.json',dict(status='COMPILED_RUNTIME_PENDING',arms=rows,work=str(work),
        source_overlay=str(overlay),GPU_launches=0,disabled_native_words_identical=True))
    print('TIMELINE_COMPILE_DONE',flush=True)

if __name__=='__main__':main()
