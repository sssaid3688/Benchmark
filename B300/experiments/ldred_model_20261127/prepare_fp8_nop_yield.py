"""Prospective test of raw bit109 on NOPs, avoiding reuse/operand changes."""
from pathlib import Path
import hashlib, json, re, struct, subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
a=json.loads((p/'fp8_read_controls_static_audit.json').read_text())
v=next(v for v in a['variants'] if v['c_source']=='rz' and v['fma_reuse']=='original')
src=p/v['filename'];raw=src.read_bytes();assert hashlib.sha256(raw).hexdigest()==v['sha256']
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
enc=lambda rows:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in rows)
sections={s.splitlines()[0].strip():parse(s) for s in src.with_suffix('.sass').read_text().split('Function : ')[1:]}
name='_Z11fp8_overlapILi3ELi1EEvPKmPmS2_iiffff';xs=sections[name]
loop=[x for x in xs if 0xae0<=x['pc']<=0x1b00]
nops=[x for x in loop if x['asm']=='NOP']
assert len(loop)==259 and len(nops)==128
assert sum((x['hi']>>41)&15 for x in loop)==390
assert all(((x['hi']>>41)&15)==1 and ((x['hi']>>58)&15)==0 for x in nops)
assert sum(((x['hi']>>45)&1)==0 for x in nops)==21
records=[]
for mode in ['all_raw1','all_raw0','quarter_raw0']:
    ys=[dict(x) for x in xs];changes=[];raw_zero_count=0
    for i,x in enumerate(nops):
        bit=1 if mode=='all_raw1' else 0 if mode=='all_raw0' else int(i%4!=0)
        y=ys[x['pc']//16];y['hi']=(x['hi']&~(1<<45))|(bit<<45)
        raw_zero_count+=int(bit==0)
        if y['hi']!=x['hi']:
            assert y['lo']==x['lo'] and (y['hi']^x['hi'])==(1<<45)
            changes.append(hex(x['pc']))
    assert raw.count(enc(xs))==1;out=raw.replace(enc(xs),enc(ys))
    assert sum(a!=b for a,b in zip(raw,out))==len(changes)
    f=p/f'fp8_nop_yield_{mode}.cubin';assert not f.exists();f.write_bytes(out)
    sass=subprocess.check_output([dump,'--dump-sass',str(f)],text=True);f.with_suffix('.sass').write_text(sass)
    expected=dict(sections);expected[name]=ys
    assert {s.splitlines()[0].strip():parse(s) for s in sass.split('Function : ')[1:]}==expected
    assert subprocess.check_output([dump,'--dump-resource-usage',str(f)],text=True)==subprocess.check_output([dump,'--dump-resource-usage',str(src)],text=True)
    ptx=subprocess.check_output([dump,'--dump-ptx',str(f)],text=True);assert '.entry' not in ptx
    records.append(dict(mode=mode,filename=f.name,sha256=hashlib.sha256(out).hexdigest(),
                        changed_pcs=changes,changed_bits=len(changes),raw_zero_nops=raw_zero_count,
                        only_raw_bit109_changes=True,all_operand_reuse_delay_scoreboard_fields_unchanged=True,
                        resource_usage_identical=True,no_ptx_fallback=True))
records.append(dict(mode='original',filename=src.name,sha256=v['sha256'],changed_bits=0,raw_zero_nops=21))
result=dict(status='STATIC PASS; runtime golden required',variants=records,
            driver=a['driver'],driver_sha256=a['driver_sha256'],full_FA_timing_used=False,
            independent_timing_inputs_used_for_prediction=False,encoded_loop_cycles=390,
            prospective_predictions={
                'active_low_one_cycle_yield':'For mask1, relative to all_raw1, original adds21, quarter_raw0 adds32, all_raw0 adds128 cycles/loop',
                'active_high_one_cycle_yield':'The same differences have negative signs; all_raw1 is slower than all_raw0 by128',
                'control':'Mask2 does not execute the changed NOPs and should remain unchanged',
                'scope':'Predictions conditional on one eligible warp per SMSP, ready next instruction, and no masking resource stall; mixed mask3 is diagnostic only'},
            references=['https://raw.githubusercontent.com/cloudcores/CuAssembler/master/CuAsm/CuControlCode.py',
                        'https://arxiv.org/html/2503.20481v1#S4'],
            reference_scope='Earlier architecture encoding/semantics, tested here rather than assumed for B300')
(p/'fp8_nop_yield_static_audit.json').write_text(json.dumps(result,indent=2)+'\n')
print('NOP_YIELD_STATIC_PASS',[(v['mode'],v['changed_bits'],v['raw_zero_nops']) for v in records])
