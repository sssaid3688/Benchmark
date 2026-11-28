"""Fold each FP8 packing PRMT into the existing native merge-C operand.

Keep every F2FP, replace only redundant PRMT with NOP/stall1. Inputs stay
normal via C.low16=0x3f00. Do not infer isolated latency from this bracket.
"""
from pathlib import Path
import re,struct,hashlib,json,subprocess,tarfile
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
raw=(p/'fp8_overlap_normal.cubin').read_bytes();s=(p/'fp8_overlap_normal.sass').read_text()
archive=p/'fp8_overlap_normal_compiler_helpers.tar.gz'
if not archive.exists():
    with tarfile.open(archive,'w:gz') as t:
        for f in sorted(p.glob('fp8_overlap_normal*')):
            if f.is_file() and f!=archive:t.add(f,arcname=f.name,recursive=False)
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
enc=lambda xs:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
out=raw;expect={};audits=[]
for sec in s.split('Function : ')[1:]:
    name=sec.splitlines()[0].strip();xs=parse(sec);assert all(x['pc']==j*16 for j,x in enumerate(xs))
    other=int(re.search(r'ILi3ELi([012])EE',name)[1]);backs=[]
    for x in xs:
        m=re.search(r'BRA(?:\.U)? .*?0x([0-9a-f]+)',x['asm'])
        if m and int(m[1],16)<x['pc']:backs.append((int(m[1],16),x['pc']))
    assert len(backs)==2
    lo,hi=next((a,b) for a,b in backs if any('F2FP' in x['asm'] for x in xs if a<=x['pc']<=b))
    nop=next(x for x in xs if x['asm']=='NOP');ys=[];merges=[];removed=[];latest={}
    for x in xs:
        y=dict(x)
        if lo<=x['pc']<=hi and x['asm'].startswith('F2FP.'):
            m=re.fullmatch(r'F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C (R\d+), \1, (R\d+), RZ',x['asm']);assert m,x
            dest,reg=m.groups();assert x['hi']&255==255
            y['hi']=(x['hi']&~255)|int(reg[1:]);y['asm']=x['asm'][:-2]+reg
            latest[dest]=reg;merges.append(hex(x['pc']))
        elif lo<=x['pc']<=hi and x['asm'].startswith('PRMT '):
            m=re.fullmatch(r'PRMT (R\d+), \1, 0x5410, (R\d+)',x['asm']);assert m,x
            assert latest[m[1]]==m[2]
            assert (x['hi']>>46)&7==7 and (x['hi']>>49)&7==7 and (x['hi']>>52)&63==0
            y['lo']=nop['lo'];y['hi']=(x['hi']&~((1<<41)-1))|(nop['hi']&((1<<41)-1))
            y['hi']=(y['hi']&~(15<<41))|(1<<41);y['asm']='NOP';removed.append(hex(x['pc']))
        ys.append(y)
    assert len(merges)==len(removed)==128
    assert not any(x['asm'].startswith(('LDL','STL','CALL')) for x in xs)
    assert raw.count(enc(xs))==1;out=out.replace(enc(xs),enc(ys));expect[name]=ys
    audits.append(dict(kernel=name,other_op=other,cvt_loop=[hex(lo),hex(hi)],merges=merges,removed_packing_helpers=removed,
        conversions_per_loop=128,nop_sites_per_loop=128,source_and_C_use_same_y_register=True,
        all_conversion_scheduling_bits_unchanged=True,new_encoded_sum=sum(max(1,(x['hi']>>41)&15) for x in ys if lo<=x['pc']<=hi)))
assert len(audits)==3
f=p/'fp8_overlap_normal_pure.cubin';f.write_bytes(out)
got=subprocess.check_output([dump,'--dump-sass',str(f)],text=True);(p/'fp8_overlap_normal_pure.sass').write_text(got)
for sec in got.split('Function : ')[1:]:assert parse(sec)==expect[sec.splitlines()[0].strip()]
ptx=subprocess.check_output([dump,'--dump-ptx',str(f)],text=True);assert '.entry' not in ptx and '.version' not in ptx
(p/'fp8_overlap_normal_static_audit.json').write_text(json.dumps(dict(status='STATIC PASS; runtime full bit checks required',
    kernels=audits,original_cubin_sha256=hashlib.sha256(raw).hexdigest(),cubin_sha256=hashlib.sha256(out).hexdigest(),
    driver_sha256=hashlib.sha256((p/'fp8_overlap_normal_driver').read_bytes()).hexdigest(),no_ptx_fallback=True,
    inputs='CVT group y low16=0x3f00, merged output interpreted as normal float near0.5; other groups unchanged',
    helpers_removed_from_execution=True,nop_issue_and_control_cost_remain=True,full_fa_timing_used=False),indent=2)+'\n')
print('FP8_OVERLAP_NORMAL_STATIC_PASS',flush=True)
