"""Test whether the yield gap survives removing all FMA source reuse hints."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest();dump='/usr/local/cuda-13.0/bin/cuobjdump'
old=json.loads((p/'fp8_dispatch_duty_static_audit.json').read_text())
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
enc=lambda xs:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
name='_Z11fp8_overlapILi3ELi1EEvPKmPmS2_iiffff';records=[];baseline=None
for mode in ['all_raw1','all_raw0']:
    v=next(v for v in old['variants'] if v['mode']==mode and v['cvt_kept']==v['fma_kept']==128)
    src=p/v['filename'];raw=src.read_bytes();assert sha(raw)==v['sha256']
    sections={s.splitlines()[0].strip():parse(s) for s in src.with_suffix('.sass').read_text().split('Function : ')[1:]}
    xs=sections[name];ys=[dict(x) for x in xs];fmas=[x for x in xs if x['asm'].startswith('FFMA2.')]
    assert len(fmas)==128 and sum('.reuse' in x['asm'] for x in fmas)==106
    changed=[]
    for x in fmas:
        reuse=(x['hi']>>58)&15;assert reuse in (0,6)
        if reuse:
            assert (x['hi']>>45)&1==1  # Existing flags are reuse, not raw0 scheduling marks.
            y=ys[x['pc']//16];y['hi']=x['hi']&~((1<<59)|(1<<60));y['asm']=x['asm'].replace('.reuse','')
            assert x['hi']^y['hi']==(1<<59)|(1<<60);changed.append(hex(x['pc']))
    assert len(changed)==106 and raw.count(enc(xs))==1
    out=raw.replace(enc(xs),enc(ys));assert sum(x!=y for x,y in zip(raw,out))==106
    f=p/f'fp8_yield_reuse_{mode}.cubin';assert not f.exists();f.write_bytes(out)
    sass=subprocess.check_output([dump,'--dump-sass',str(f)],text=True);f.with_suffix('.sass').write_text(sass)
    expected=dict(sections);expected[name]=ys
    assert {s.splitlines()[0].strip():parse(s) for s in sass.split('Function : ')[1:]}==expected
    assert subprocess.check_output([dump,'--dump-resource-usage',str(f)],text=True)==subprocess.check_output([dump,'--dump-resource-usage',str(src)],text=True)
    assert '.entry' not in subprocess.check_output([dump,'--dump-ptx',str(f)],text=True)
    if baseline is None:baseline=(out,ys)
    else:
        prior,rs=baseline;assert sum(x!=y for x,y in zip(prior,out))==126
        diffs=[(x,y) for x,y in zip(rs,ys) if x!=y];assert len(diffs)==126
        assert all(x['lo']==y['lo'] and x['hi']^y['hi']==1<<45 and (x['hi']>>41)&15==2 and x['asm']==y['asm'] for x,y in diffs)
    records.append(dict(mode=mode,cvt_kept=128,fma_kept=128,fma_reuse='off',filename=f.name,sha256=sha(out),
                        cleared_reuse_pcs=changed,changed_bits=212,changed_bytes=106,
                        yield_pair_only126_bit109_changes=True,all_other_fields_unchanged=True,no_ptx_fallback=True))
result=dict(status='STATIC PASS; full arithmetic runtime golden still required',variants=records,
            driver=old['driver'],driver_sha256=old['driver_sha256'],full_FA_timing_used=False,
            prospective_predictions=['If the large mixed yield gap depends on FMA reuse hints, clearing both hints should greatly reduce that gap',
                                     'A surviving large gap rejects a reuse-hint-only explanation and points to broader dispatch/read-allocation coupling',
                                     'Neither outcome alone establishes a specific cache/bank or arbitration mechanism'])
(p/'fp8_yield_reuse_static_audit.json').write_text(json.dumps(result,indent=2)+'\n')
# Save explicit finite runner and independent checker, not hidden dynamic execution.
s=(p/'run_fp8_dispatch_duty.py').read_text().replace('fp8_dispatch_duty','fp8_yield_reuse')
start=s.index('order=[');end=s.index('\nfor c,f,mode in order:',start)
s=s[:start]+"order=[(128,128,'all_raw1'),(128,128,'all_raw0'),(128,128,'all_raw0'),(128,128,'all_raw1')]"+s[end:]
f=p/'run_fp8_yield_reuse.py';assert not f.exists();compile(s,str(f),'exec');f.write_text(s)
s=(p/'audit_fp8_dispatch_duty.py').read_text().replace('fp8_dispatch_duty','fp8_yield_reuse')
s=s.replace('assert len(paths)==9','assert len(paths)==4').replace('for c,f in [(0,0),(128,0),(0,128),(128,128)]:','for c,f in [(128,128)]:')
s=s.replace('configurations=162,ordinary_launches=3240,final_output_files=162','configurations=72,ordinary_launches=1440,final_output_files=72')
f=p/'audit_fp8_yield_reuse.py';assert not f.exists();compile(s,str(f),'exec');f.write_text(s)
print('YIELD_REUSE_STATIC_PASS_2_ARMS_ONLY_REUSE_CLEAR_COMMON',flush=True)
