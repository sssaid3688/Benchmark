"""Common zero setup plus independent C-register and FMA reuse controls.

Only the CVT/FMA pair is changed. All variants use the same four zero MOVs
and detour before the CVT loop. Scratch registers are dead on that path.
No physical register-bank mapping is assumed.
"""
from pathlib import Path
import re,struct,json,hashlib,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
raw=(p/'fp8_overlap_pure.cubin').read_bytes()
assert hashlib.sha256(raw).hexdigest()=='e5696a2ca32aaaade77289b9c255ec50f554467be50b1eadeb8bf86785971ccc'
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
encode=lambda rows:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in rows)
sections={s.splitlines()[0].strip():parse(s) for s in (p/'fp8_overlap_pure.sass').read_text().split('Function : ')[1:]}
name='_Z11fp8_overlapILi3ELi1EEvPKmPmS2_iiffff';xs=sections[name];by={x['pc']:x for x in xs}
assert all(x['pc']==i*16 for i,x in enumerate(xs))
assert by[0x200]['asm']=='@!P0 BRA 0xaa0'
assert by[0x150]['asm']=='IMAD.MOV.U32 R25, RZ, RZ, 0x1'
assert by[0xa90]['asm']=='BRA 0x1b10'
assert by[0x1b20]['asm']=='LDC.64 R4, c[0x0][0x388]'
assert by[0x1d00]['asm']=='EXIT' and by[0x1d10]['asm']=='BRA 0x1d10'
padding=list(range(0x1d20,0x1d70,16));assert len(padding)==5 and all(by[pc]['asm']=='NOP' for pc in padding)
for x in xs:
    if 'BRA' in x['asm'] or 'BSSY' in x['asm']:
        assert not set(int(t,16) for t in re.findall(r'0x([0-9a-f]+)',x['asm']))&set(padding)

def branch(x,pc,target):
    y=dict(x,pc=pc);delta=target-pc-16;assert -(1<<31)<delta<(1<<31) and delta%16==0
    y['lo']=(x['lo']&~((0xff<<16)|(0xfffffffc<<32)))|(((delta>>2)&0xff)<<16)|(((delta>>8)&0xfffffffc)<<32)
    y['hi']=(x['hi']&~0x3ffff)|(0x3ffff if delta<0 else 0)
    y['asm']=re.sub(r'0x[0-9a-f]+$',hex(target),x['asm'])
    return y

# Validate the relative-branch encoder against every original nonuniform BRA.
branch_examples=0
for x in xs:
    m=re.search(r'\bBRA (0x[0-9a-f]+)$',x['asm'])
    if m:
        assert branch(x,x['pc'],int(m[1],16))==x;branch_examples+=1
assert branch_examples==4

# Group0 enters aa0; group1 takes a different path. R4/R5 are redefined together
# by the first post-loop LDC. R24/R25 have no post-branch use on group0's path.
for x in xs:
    if 0xaa0<=x['pc']<0x1b20:
        assert not re.search(r'\bR(?:4|5|24|25)\b',x['asm'])
    if 0x1b20<=x['pc']<=0x1c50:
        assert not re.search(r'\bR(?:24|25)\b',x['asm'])
common=[dict(x) for x in xs]
common[0x200//16]=branch(by[0x200],0x200,0x1d20)
for pc,reg in zip(padding[:4],[4,5,24,25]):
    x=dict(by[0x150],pc=pc)
    x['lo']=(x['lo']&~((255<<16)|(0xffffffff<<32)))|(reg<<16)
    x['asm']=f'IMAD.MOV.U32 R{reg}, RZ, RZ, 0x0'
    common[pc//16]=x
common[padding[-1]//16]=branch(by[0xa90],padding[-1],0xaa0)
common_changed=[hex(x['pc']) for x,y in zip(xs,common) if x!=y]
assert len(common_changed)==6

bs=[]
for x in xs:
    if x['asm'].startswith('F2FP.'):
        b=x['asm'].split(',')[-2].strip()
        if b not in bs:bs.append(b)
assert len(bs)==8 and len([x for x in xs if x['asm'].startswith('F2FP.')])==128
fmas=[x for x in xs if x['asm'].startswith('FFMA2.')];assert len(fmas)==128
assert all(re.fullmatch(r'FFMA2.FTZ R\d+, R\d+.F32x2.HI_LO, R4(?:.reuse)?.F32, R5(?:.reuse)?.F32',x['asm']) for x in fmas)
# Only R4/R5 reuse flags, bits59/60; operand values are unchanged throughout
# each loop and reloaded to the same values at each backedge.
reuse_mask=(1<<59)|(1<<60)
for x in fmas:
    flags=((x['hi']>>59)&1,(x['hi']>>60)&1)
    assert flags==(int('R4.reuse' in x['asm']),int('R5.reuse' in x['asm']))
resource=subprocess.check_output([dump,'--dump-resource-usage',str(p/'fp8_overlap_pure.cubin')],text=True)
records=[];candidates=['rz','alias','rotate1','r4','r5','r24','r25']
for mode in ['original','off']:
    paired={}
    for c in candidates:
        ys=[dict(x) for x in common];changes=[]
        for y in ys:
            if y['asm'].startswith('F2FP.'):
                b=y['asm'].split(',')[-2].strip()
                reg='RZ' if c=='rz' else b if c=='alias' else bs[(bs.index(b)+1)%8] if c=='rotate1' else c.upper()
                y['hi']=(y['hi']&~255)|(255 if reg=='RZ' else int(reg[1:]))
                y['asm']=y['asm'][:-2]+reg
            if y['asm'].startswith('FFMA2.') and mode=='off':
                y['hi']=y['hi']&~reuse_mask
                y['asm']=y['asm'].replace('R4.reuse','R4').replace('R5.reuse','R5')
        for a,b in zip(common,ys):
            if a!=b:
                assert a['lo']==b['lo']
                mask=255 if a['asm'].startswith('F2FP.') else reuse_mask
                assert not ((a['hi']^b['hi'])&~mask)
                changes.append(hex(a['pc']))
        assert raw.count(encode(xs))==1
        out=raw.replace(encode(xs),encode(ys));assert len(out)==len(raw)
        if c=='rz':paired[mode]=out
        else:assert sum(a!=b for a,b in zip(paired[mode],out))==128
        stem=f'fp8_read_controls_{c}_{mode}';f=p/(stem+'.cubin');f.write_bytes(out)
        dis=subprocess.check_output([dump,'--dump-sass',str(f)],text=True);(p/(stem+'.sass')).write_text(dis)
        expected=dict(sections);expected[name]=ys
        got={s.splitlines()[0].strip():parse(s) for s in dis.split('Function : ')[1:]};assert got==expected
        assert subprocess.check_output([dump,'--dump-resource-usage',str(f)],text=True)==resource
        ptx=subprocess.check_output([dump,'--dump-ptx',str(f)],text=True);assert '.entry' not in ptx and '.version' not in ptx
        records.append(dict(c_source=c,fma_reuse=mode,filename=f.name,sha256=hashlib.sha256(out).hexdigest(),
            changed_pcs_from_common=changes,resource_usage_identical=True,no_ptx_fallback=True))

record=dict(status='STATIC PASS; runtime golden required',variants=records,common_changed_pcs=common_changed,
    common_zero_registers=[4,5,24,25],setup_executed_once_on_CVT_path=True,branch_encoder_examples=branch_examples,
    scratch_liveness='R4/R5 unused on group0 until post-loop LDC.64 redefines pair; R24/R25 not subsequently used',
    fma_reuse_bit_positions=[59,60],bank_mapping_assumed=False,full_fa_timing_used=False,
    driver='fp8_fma_duty_driver',driver_sha256=hashlib.sha256((p/'fp8_fma_duty_driver').read_bytes()).hexdigest(),
    baseline_sha256=hashlib.sha256(raw).hexdigest(),
    limitations=['Setup detour is common but inside clock envelope once; use multiple loop lengths',
        'Constant C versus rotating C changes register reuse pattern as well as index',
        'No physical register bank mapping asserted from register number parity'])
(p/'fp8_read_controls_static_audit.json').write_text(json.dumps(record,indent=2)+'\n')
print('FP8_READ_CONTROLS_STATIC_PASS',len(records),common_changed)
