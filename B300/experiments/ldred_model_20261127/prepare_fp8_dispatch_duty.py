"""Factorial issue-only controls; matched yield arms differ only in bit109.

Replace CVT and/or FMA with schedule-preserving NOPs commonly in both arms.
The host separately checks identity or arithmetic outputs for every launch.
"""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest();dump='/usr/local/cuda-13.0/bin/cuobjdump'
old=json.loads((p/'fp8_f2fp_yield_static_audit.json').read_text())
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
enc=lambda xs:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
name='_Z11fp8_overlapILi3ELi1EEvPKmPmS2_iiffff';records=[];pair_bytes={};ctrl=((1<<17)-1)<<41
for mode in ['all_raw1','all_raw0']:
    v=next(v for v in old['variants'] if v['mode']==mode);src=p/v['filename'];raw=src.read_bytes();assert sha(raw)==v['sha256']
    sections={s.splitlines()[0].strip():parse(s) for s in src.with_suffix('.sass').read_text().split('Function : ')[1:]}
    xs=sections[name];nop=next(x for x in xs if x['asm']=='NOP');resource=subprocess.check_output([dump,'--dump-resource-usage',str(src)],text=True)
    cvt=[x for x in xs if 0xae0<=x['pc']<0x1b00 and x['asm'].startswith('F2FP.')]
    fma=[x for x in xs if 0x250<=x['pc']<0xa80 and x['asm'].startswith('FFMA2.')]
    assert len(cvt)==len(fma)==128
    assert all((x['hi']>>46)&7==7 and (x['hi']>>49)&7==7 for x in cvt+fma)
    for keep_cvt,keep_fma in [(128,128),(0,0),(128,0),(0,128)]:
        ys=[dict(x) for x in xs];changed=[]
        for x in (cvt if not keep_cvt else [])+(fma if not keep_fma else []):
            y=ys[x['pc']//16];y['lo']=nop['lo'];y['hi']=(nop['hi']&~ctrl)|(x['hi']&ctrl);y['asm']='NOP'
            assert ((x['hi']^y['hi'])&ctrl)==0;changed.append(hex(x['pc']))
        assert len(changed)==256-keep_cvt-keep_fma and raw.count(enc(xs))==1
        out=raw.replace(enc(xs),enc(ys));assert len(out)==len(raw)
        if changed:
            f=p/f'fp8_dispatch_duty_c{keep_cvt}_f{keep_fma}_{mode}.cubin';assert not f.exists();f.write_bytes(out)
            sass=subprocess.check_output([dump,'--dump-sass',str(f)],text=True);f.with_suffix('.sass').write_text(sass)
            expected=dict(sections);expected[name]=ys
            assert {s.splitlines()[0].strip():parse(s) for s in sass.split('Function : ')[1:]}==expected
            assert subprocess.check_output([dump,'--dump-resource-usage',str(f)],text=True)==resource
            assert '.entry' not in subprocess.check_output([dump,'--dump-ptx',str(f)],text=True)
        else:f=src
        key=keep_cvt,keep_fma
        if mode=='all_raw1':pair_bytes[key]=(out,ys)
        else:
            baseline,rs=pair_bytes[key];assert len(out)==len(baseline) and sum(a!=b for a,b in zip(out,baseline))==126
            diffs=[(x,y) for x,y in zip(rs,ys) if x!=y];assert len(diffs)==126
            assert all(x['pc']==y['pc'] and x['asm']==y['asm'] and x['lo']==y['lo'] and x['hi']^y['hi']==1<<45
                       and (x['hi']>>41)&15==2 for x,y in diffs)
        records.append(dict(mode=mode,cvt_kept=keep_cvt,fma_kept=keep_fma,filename=f.name,sha256=sha(out),
                            removed_arithmetic_pcs=changed,schedule_fields_preserved=True,metadata_unchanged=True,
                            no_ptx_fallback=True,yield_pair_only126_bit109_changes=True))

source=(p/'fp8_fma_duty_driver.cu').read_text();s=source
anchor='   Bits expected[4][8];';assert s.count(anchor)==1
s=s.replace(anchor,'   const char* cvt_count=getenv("FP8_CVT_KEPT");if(!cvt_count)exit(8);\n   int cvt_kept=atoi(cvt_count);if(cvt_kept!=0&&cvt_kept!=128)exit(8);\n'+anchor)
assert s.count('if(op==3){')==1;s=s.replace('if(op==3){','if(op==3&&cvt_kept){')
region=lambda v:v[v.index('template<int O>'):v.index('template<int A,int B> void run')]
assert region(s)==region(source)
f=p/'fp8_dispatch_duty_driver.cu';assert not f.exists();f.write_text(s)
driver=p/'fp8_dispatch_duty_driver';assert not driver.exists()
cmd=['/usr/local/cuda-13.0/bin/nvcc','-O3','-gencode','arch=compute_103a,code=sm_103a','-DPORT_DRIVER=1',str(f),'-lcuda','-o',str(driver)]
(p/'fp8_dispatch_duty_build_command.json').write_text(json.dumps(cmd,indent=2)+'\n')
r=subprocess.run(cmd,capture_output=True,text=True);(p/'fp8_dispatch_duty_build.log').write_text(r.stdout+r.stderr);r.check_returncode()
result=dict(status='STATIC PASS; runtime identity/arithmetic golden still required',variants=records,
            driver=driver.name,driver_sha256=sha(driver.read_bytes()),driver_source_sha256=sha(f.read_bytes()),
            device_source_region_unchanged=True,full_FA_timing_used=False,
            prospective_predictions=['Next-cycle-only yield model predicts zero mixed delta in every matched pair; existing full/full holdout already contradicts it',
                                     'A pure NOP/NOP delta establishes effect without target arithmetic/RF reads; zero narrows it to arithmetic/backpressure coupling',
                                     'NOP/FMA tests same raw changes on NOP opcodes; CVT/NOP tests conversion without competing packed arithmetic',
                                     'Only matched yield arms are single-variable comparisons; duty transformations intentionally remove arithmetic and operand reads commonly'],
            limits=['Pure-NOP loops still contain unchanged uniform loop control, backward branches, input/output and clock envelope',
                    'Does not alone identify physical priority, allocation or register-cache implementation'])
(p/'fp8_dispatch_duty_static_audit.json').write_text(json.dumps(result,indent=2)+'\n')
print('DISPATCH_DUTY_STATIC_PASS',len(records),'PAIRED_ONLY_BIT109',flush=True)
