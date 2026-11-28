"""Same full cubin bytes except the third source register of each F2FP.

Use another chain's read-only y register. Original integer-float y inputs all
have low16=0, so every variant has identical numerical outputs to C=RZ.
No claim about register-bank numbering is made.
"""
from pathlib import Path
from collections import Counter
import re,json,struct,hashlib,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
raw=(p/'fp8_overlap_pure.cubin').read_bytes();prior=json.loads((p/'fp8_overlap_static_audit.json').read_text())
assert hashlib.sha256(raw).hexdigest()==prior['cubin_sha256']
s=(p/'fp8_overlap_pure.sass').read_text()
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda text:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,text)]
enc=lambda rows:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in rows)
sections={part.splitlines()[0].strip():parse(part) for part in s.split('Function : ')[1:]}
assert len(sections)==3
kernel_audits={}
for name,xs in sections.items():
    old=next(k for k in prior['kernels'] if k['kernel']==name);lo,hi=map(lambda x:int(x,16),old['cvt_loop'])
    roi=[x for x in xs if lo<=x['pc']<=hi];bs=[];dests=[]
    for x in roi:
        if x['asm'].startswith('F2FP.'):
            m=re.fullmatch(r'F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C (R\d+), \1, (R\d+), RZ',x['asm']);assert m
            dest,b=m.groups();dests.append(dest)
            if b not in bs:bs.append(b)
        else:assert x['asm'].split()[0] in ('UIADD3','UISETP.NE.AND','@UP0','BRA.U','NOP'),x
    assert len(bs)==8 and len(dests)==128 and not set(dests)&set(bs)
    assert all(v==16 for v in Counter(dests).values())
    # No instruction in this loop writes any of the eight y source registers.
    # Non-conversion instructions only write uniform registers/predicates.
    kernel_audits[name]=dict(cvt_loop=old['cvt_loop'],ordered_readonly_y_registers=bs,
        readonly_registers_not_conversion_destinations=True,conversions=128)
base_resources=subprocess.check_output([dump,'--dump-resource-usage',str(p/'fp8_overlap_pure.cubin')],text=True)
records=[]
for rotation in [-1,0,1,2,4]:
    out=raw;expected={};changes=[]
    for name,xs in sections.items():
        bs=kernel_audits[name]['ordered_readonly_y_registers'];ys=[]
        for x in xs:
            y=dict(x)
            if rotation>=0 and x['asm'].startswith('F2FP.'):
                b=x['asm'].split(',')[-2].strip();c=bs[(bs.index(b)+rotation)%8]
                assert x['hi']&255==255
                y['hi']=(x['hi']&~255)|int(c[1:]);y['asm']=x['asm'][:-2]+c
                changes.append(dict(kernel=name,pc=hex(x['pc']),src_b=b,src_c=c,distinct=c!=b))
            ys.append(y)
        assert raw.count(enc(xs))==1;out=out.replace(enc(xs),enc(ys));expected[name]=ys
    assert len(out)==len(raw)
    assert sum(a!=b for a,b in zip(raw,out))==(384 if rotation>=0 else 0)
    assert len(changes)==(384 if rotation>=0 else 0)
    if rotation>0:assert all(c['distinct'] for c in changes)
    stem='fp8_c_rotation_'+('rz' if rotation<0 else str(rotation));f=p/(stem+'.cubin');f.write_bytes(out)
    dis=subprocess.check_output([dump,'--dump-sass',str(f)],text=True);(p/(stem+'.sass')).write_text(dis)
    for part in dis.split('Function : ')[1:]:assert parse(part)==expected[part.splitlines()[0].strip()]
    resource=subprocess.check_output([dump,'--dump-resource-usage',str(f)],text=True);assert resource==base_resources
    ptx=subprocess.check_output([dump,'--dump-ptx',str(f)],text=True);assert '.entry' not in ptx and '.version' not in ptx
    records.append(dict(rotation=rotation,filename=f.name,sha256=hashlib.sha256(out).hexdigest(),
        changed_bytes=384 if rotation>=0 else 0,changes=changes,no_ptx_fallback=True,resource_usage_identical=True,
        all_control_bits_and_metadata_unchanged=True))
(p/'fp8_c_rotation_static_audit.json').write_text(json.dumps(dict(status='STATIC PASS; full-array runtime checks required',
    baseline_sha256=prior['cubin_sha256'],kernels=kernel_audits,variants=records,
    inputs='Common original input y=j+2 is exactly representable FP32 with low16=0 for j0..7',
    register_bank_mapping_assumed=False,full_fa_timing_used=False),indent=2)+'\n')
print('FP8_C_ROTATION_STATIC_PASS',[(r['rotation'],r['changed_bytes']) for r in records])
