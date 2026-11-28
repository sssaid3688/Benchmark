"""Remove compiler-inserted masks from in-place F2FP feedback chains.

The native conversion has C=RZ. Its zero upper half is validated bit-for-bit.
Mask sites become NOP with stall1; all CVT and other-op words stay unchanged.
NOP issue work remains and must be included when interpreting overlap.
"""
from pathlib import Path
import re,struct,subprocess,json,hashlib,tarfile
from collections import Counter
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
raw=(p/'fp8_overlap_probe.cubin').read_bytes();sass=(p/'fp8_overlap_probe.sass').read_text()
archive=p/'fp8_overlap_compiler_helpers.tar.gz'
if not archive.exists():
    with tarfile.open(archive,'w:gz') as t:
        for f in sorted(p.glob('fp8_overlap_*')):
            if f.is_file() and f!=archive:t.add(f,arcname=f.name,recursive=False)
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
enc=lambda rows:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in rows)
out=raw;audits=[];expected={}
for sec in sass.split('Function : ')[1:]:
    name=sec.splitlines()[0].strip();other=int(re.search(r'ILi3ELi([012])EE',name)[1]);xs=parse(sec)
    assert all(x['pc']==16*j for j,x in enumerate(xs))
    assert not any(x['asm'].startswith(('LDL','STL','CALL')) for x in xs)
    backs=[]
    for x in xs:
        m=re.search(r'BRA(?:\.U)? .*?0x([0-9a-f]+)',x['asm'])
        if m and int(m[1],16)<x['pc']:backs.append((int(m[1],16),x['pc']))
    assert len(backs)==2
    cvt_lo,cvt_hi=next((lo,hi) for lo,hi in backs if any('F2FP.' in x['asm'] for x in xs if lo<=x['pc']<=hi))
    roi=[x for x in xs if cvt_lo<=x['pc']<=cvt_hi]
    counts=Counter(x['asm'].split()[0] for x in roi)
    assert counts['F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C']==128 and counts['LOP3.LUT']==128
    template=next(x for x in xs if x['asm']=='NOP');ys=[];changes=[]
    for x in xs:
        y=dict(x)
        if cvt_lo<=x['pc']<=cvt_hi and x['asm'].startswith('LOP3.'):
            assert re.fullmatch(r'LOP3.LUT (R\d+), \1, 0xffff, RZ, 0xc0, !PT',x['asm'])
            assert (x['hi']>>46)&7==7 and (x['hi']>>49)&7==7 and (x['hi']>>52)&63==0
            y['lo']=template['lo'];y['hi']=(x['hi']&~((1<<41)-1))|(template['hi']&((1<<41)-1))
            y['hi']=(y['hi']&~(15<<41))|(1<<41);y['asm']='NOP'
            changes.append(hex(x['pc']))
        if 'F2FP.' in x['asm']:
            assert re.fullmatch(r'F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C (R\d+), \1, R\d+, RZ',x['asm'])
        ys.append(y)
    assert len(changes)==128 and raw.count(enc(xs))==1
    out=out.replace(enc(xs),enc(ys));expected[name]=ys
    # The original compiler consumes each CVT result in an in-place mask.
    # Removing masks leaves longer gaps to the next dependent CVT than that
    # compiler-scheduled CVT->mask gap. Check static encoded clocks per chain.
    def dependency_gaps(items,target):
        clock=0;last={};gaps=[]
        for x in items+items:
            op=x['asm'].split()[0]
            if op.startswith('F2FP'):
                reg=re.search(r' R(\d+),',x['asm'])[1]
                if target=='cvt' and reg in last:gaps.append(clock-last[reg])
                last[reg]=clock
            elif target=='mask' and op=='LOP3.LUT':
                reg=re.search(r' R(\d+),',x['asm'])[1];gaps.append(clock-last[reg])
            clock+=max(1,(x['hi']>>41)&15)
        return gaps
    oldgaps=dependency_gaps(roi,'mask');newroi=[x for x in ys if cvt_lo<=x['pc']<=cvt_hi]
    newgaps=dependency_gaps(newroi,'cvt')
    assert min(newgaps)>=min(oldgaps)
    audits.append(dict(kernel=name,other_op=other,cvt_loop=[hex(cvt_lo),hex(cvt_hi)],backedges=backs,
        conversions_per_loop=128,nop_sites_per_loop=128,changed_sites=changes,
        original_encoded_sum=sum(max(1,(x['hi']>>41)&15) for x in roi),
        new_encoded_sum=sum(max(1,(x['hi']>>41)&15) for x in newroi),
        compiler_min_cvt_to_mask_gap=min(oldgaps),new_min_cvt_dependency_gap=min(newgaps),
        all_conversion_and_other_role_instructions_unchanged=True))
assert len(audits)==3
f=p/'fp8_overlap_pure.cubin';f.write_bytes(out)
s=subprocess.check_output([dump,'--dump-sass',str(f)],text=True);(p/'fp8_overlap_pure.sass').write_text(s)
for sec in s.split('Function : ')[1:]:assert parse(sec)==expected[sec.splitlines()[0].strip()]
ptx=subprocess.check_output([dump,'--dump-ptx',str(f)],text=True);assert '.entry' not in ptx and '.version' not in ptx
record=dict(status='STATIC PASS; runtime numerical checks required',kernels=audits,
    cubin_sha256=hashlib.sha256(out).hexdigest(),original_cubin_sha256=hashlib.sha256(raw).hexdigest(),
    driver_sha256=hashlib.sha256((p/'fp8_overlap_probe_driver').read_bytes()).hexdigest(),no_ptx_fallback=True,
    helpers_removed_from_execution=True,nop_issue_and_control_cost_remain=True,
    conversion_latency_inferred=False,full_fa_timing_used=False,
    limitations=['Reinterpreted FP8 feedback converges to subnormal bit patterns, unlike typical softmax input distributions',
        'All counted conversions remain native unconditional instructions; final output alone cannot prove every iteration',
        'Compare same-runtime-mask resource overlap, not a complete FA prediction'])
(p/'fp8_overlap_static_audit.json').write_text(json.dumps(record,indent=2)+'\n')
print(json.dumps(record),flush=True)
