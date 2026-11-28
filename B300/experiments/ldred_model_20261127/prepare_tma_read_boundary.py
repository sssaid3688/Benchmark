"""Align clocks to one TMA and vary only the end-clock read-tag wait bit.

Moving the start clock never shortens the original operand preparation gaps:
its old one-cycle interval is retained on the preceding instruction. Both
early/wait arms share this common transformation.
"""
from pathlib import Path
import re,struct,subprocess,json,hashlib
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
raw=(p/'tma_read_probe').read_bytes();sass=(p/'tma_read_probe.sass').read_text()
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
sections=[]
for part in sass.split('Function : ')[1:]:
    name=part.splitlines()[0].strip()
    xs=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,part)]
    assert all(x['pc']==j*16 for j,x in enumerate(xs))
    clocks=[j for j,x in enumerate(xs) if 'SR_CLOCKLO' in x['asm']]
    targets=[j for j,x in enumerate(xs) if x['asm'].startswith('UTMALDG.4D')]
    assert len(clocks)==2 and len(targets)==1
    start,end=clocks;tma=targets[0];assert start<tma<end and end==tma+2
    assert xs[tma+1]['asm']=='NOP'
    assert (xs[tma]['hi']>>49)&7==0 and (xs[end]['hi']>>52)&63==0
    assert (xs[start]['hi']>>41)&15==1
    assert ((xs[start]['hi']>>46)&7)==7 and ((xs[start]['hi']>>49)&7)==7 and ((xs[start]['hi']>>52)&63)==0
    r=int(re.search(r'CS2R R(\d+)',xs[start]['asm'])[1])
    live=re.compile(r'(?<![A-Z0-9_])R(?:'+str(r)+'|'+str(r+1)+r')(?![0-9])')
    assert not any(live.search(x['asm']) for x in xs[start+1:tma])
    for x in xs:
        if 'BRA' in x['asm']:
            for target in re.findall(r'0x([0-9a-f]+)',x['asm']):
                assert not xs[start]['pc']<int(target,16)<xs[tma]['pc'],'Incoming branch into rotated preparation block'
    ys=[dict(x) for x in xs]
    old_stall=(ys[start-1]['hi']>>41)&15;assert old_stall+1<=15
    ys[start-1]['hi']=(ys[start-1]['hi']&~(15<<41))|((old_stall+1)<<41)
    shifted=xs[start+1:tma]+[xs[start]]
    for j,x in enumerate(shifted,start):ys[j]=dict(x,pc=xs[j]['pc'])
    info=dict(name=name,old_start=hex(xs[start]['pc']),start=hex(xs[tma-1]['pc']),
        tma=hex(xs[tma]['pc']),end=hex(xs[end]['pc']),read_tag=0,
        original_start_clock_stall_preserved_at=hex(xs[start-1]['pc']),
        preceding_stall_before=old_stall,preceding_stall_after=old_stall+1,
        tma_opcode=xs[tma]['asm'],start_to_tma_encoded_cycles=1,
        tma_to_early_end_encoded_cycles=2)
    sections.append((xs,ys,end,info))
assert len(sections)==3
encode=lambda xs:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
audits={}
for mode in ('early','wait'):
    binary=raw;expected={}
    for xs,ys,end,info in sections:
        zs=[dict(x) for x in ys]
        if mode=='wait':zs[end]['hi']|=1<<52
        needle=encode(xs);assert binary.count(needle)==1
        binary=binary.replace(needle,encode(zs));expected[info['name']]=zs
    f=p/('tma_read_'+mode);f.write_bytes(binary);f.chmod(0o755)
    output=subprocess.check_output([dump,'--dump-sass',str(f)],text=True)
    (p/('tma_read_'+mode+'.sass')).write_text(output)
    for part in output.split('Function : ')[1:]:
        name=part.splitlines()[0].strip()
        actual=[(int(m[1],16),m[2].strip(),int(m[3],16),int(m[4],16)) for m in re.finditer(pat,part)]
        assert actual==[(x['pc'],x['asm'],x['lo'],x['hi']) for x in expected[name]]
    pt=subprocess.check_output([dump,'--dump-ptx',str(f)],text=True)
    assert '.entry' not in pt and '.version' not in pt
    audits[mode]=dict(sha256=hashlib.sha256(binary).hexdigest(),no_ptx_fallback=True)
a=(p/'tma_read_early').read_bytes();b=(p/'tma_read_wait').read_bytes()
diff=[(i,x,y) for i,(x,y) in enumerate(zip(a,b)) if x!=y]
assert len(a)==len(b) and len(diff)==3 and all(x^y==16 for _,x,y in diff)
result=dict(status='STATIC PASS; matched runtime golden checks still required',
    original_sha256=hashlib.sha256(raw).hexdigest(),variants=audits,kernels=[x[3] for x in sections],
    early_wait_byte_differences=len(diff),one_end_clock_wait_bit_per_kernel=True,
    all_operand_preparation_intervals_preserved_or_increased=True,
    limitations=['Probe copies unswizzled 4D boxes; native FA layout/traffic differs',
        'Read-tag completion is operand capture, not completion of data transfer',
        'Original protocol smoke validates transactions; every patched launch must still check all bytes and phase states',
        'No NCU source instrumentation; binary-copy identity and no-PTX checks are used'])
(p/'tma_read_boundary_audit.json').write_text(json.dumps(result,indent=2))
print('TMA_READ_BOUNDARY_STATIC_PASS',len(diff),'single-bit differences')
