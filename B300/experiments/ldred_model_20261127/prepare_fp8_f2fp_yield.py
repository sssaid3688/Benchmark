"""Check yield exclusion hidden by delay2 on F2FP, with NOP yields disabled."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
a=json.loads((p/'fp8_nop_yield_static_audit.json').read_text())
v=next(v for v in a['variants'] if v['mode']=='all_raw1')
src=p/v['filename'];raw=src.read_bytes();assert hashlib.sha256(raw).hexdigest()==v['sha256']
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
enc=lambda rows:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in rows)
sections={s.splitlines()[0].strip():parse(s) for s in src.with_suffix('.sass').read_text().split('Function : ')[1:]}
name='_Z11fp8_overlapILi3ELi1EEvPKmPmS2_iiffff';xs=sections[name]
targets=[x for x in xs if x['asm'].startswith('F2FP.') and ((x['hi']>>41)&15)==2]
assert len(targets)==126 and sum(((x['hi']>>45)&1)==0 for x in targets)==21
assert all('.reuse' not in x['asm'] and ((x['hi']>>58)&15)==0 for x in targets)
records=[]
for mode,bit in [('all_raw1',1),('all_raw0',0)]:
    ys=[dict(x) for x in xs];pcs=[]
    for x in targets:
        y=ys[x['pc']//16];y['hi']=(x['hi']&~(1<<45))|(bit<<45)
        if y['hi']!=x['hi']:
            assert y['lo']==x['lo'] and (y['hi']^x['hi'])==(1<<45);pcs.append(hex(x['pc']))
    assert raw.count(enc(xs))==1;out=raw.replace(enc(xs),enc(ys))
    assert sum(x!=y for x,y in zip(raw,out))==len(pcs)
    f=p/f'fp8_f2fp_yield_{mode}.cubin';assert not f.exists();f.write_bytes(out)
    sass=subprocess.check_output([dump,'--dump-sass',str(f)],text=True);f.with_suffix('.sass').write_text(sass)
    expected=dict(sections);expected[name]=ys
    assert {s.splitlines()[0].strip():parse(s) for s in sass.split('Function : ')[1:]}==expected
    assert subprocess.check_output([dump,'--dump-resource-usage',str(f)],text=True)==subprocess.check_output([dump,'--dump-resource-usage',str(src)],text=True)
    assert '.entry' not in subprocess.check_output([dump,'--dump-ptx',str(f)],text=True)
    records.append(dict(mode=mode,filename=f.name,sha256=hashlib.sha256(out).hexdigest(),
                        changed_pcs=pcs,changed_bits=len(pcs),raw_zero_f2fp_delay2=0 if bit else 126,
                        only_raw_bit109_changes=True,all_other_fields_unchanged=True,no_ptx_fallback=True))
records.append(dict(mode='original',filename=src.name,sha256=v['sha256'],changed_bits=0,raw_zero_f2fp_delay2=21))
result=dict(status='STATIC PASS; runtime golden required',variants=records,driver=a['driver'],driver_sha256=a['driver_sha256'],
            full_FA_timing_used=False,NOP_raw0_count=0,two_delay1_F2FP_unchanged=True,
            prospective_prediction='In mask1, all126 raw0 versus all126 raw1 should add0 cycles per loop if one-cycle exclusion is hidden by encoded delay2; mask2 unchanged-path control; mask3 diagnostic',
            inference_scope='F2FP delay2 in this independent scaffold; no complete arbitration policy inferred')
(p/'fp8_f2fp_yield_static_audit.json').write_text(json.dumps(result,indent=2)+'\n')
# Reuse the already audited finite host runner, preserving warmup/measurement
# and data checks. Save the generated plain source for direct inspection.
s=(p/'run_fp8_nop_yield.py').read_text().replace('fp8_nop_yield','fp8_f2fp_yield').replace('raw_zero_nops','raw_zero_f2fp_delay2')
old="['original','all_raw1','all_raw0','quarter_raw0','original']"
assert s.count(old)==1;s=s.replace(old,"['original','all_raw1','all_raw0','original']")
f=p/'run_fp8_f2fp_yield.py';assert not f.exists();compile(s,str(f),'exec');f.write_text(s)
print('F2FP_DELAY2_STATIC_PASS',[(v['mode'],v['changed_bits']) for v in records])
