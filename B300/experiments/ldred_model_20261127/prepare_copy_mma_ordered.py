"""Explicit before/after-thread-sync fences, common to all numeric controls."""
from pathlib import Path
import json,re,subprocess,hashlib,struct
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
original=(p/'copy_mma_stream.cu').read_text()
assert original.count('cluster.sync();')==5
replacement='asm volatile("tcgen05.fence::before_thread_sync;":::"memory");cluster.sync();asm volatile("tcgen05.fence::after_thread_sync;":::"memory");'
source=original.replace('cluster.sync();',replacement)
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
build=json.loads((p/'copy_mma_stream_build_command.json').read_text());reference=None
for holdout in (False,True):
    name='copy_mma_stream_ordered'+('_holdout' if holdout else '')
    s=source.replace('std::vector<int>{1,2,4,8,16}','std::vector<int>{3,6,12}') if holdout else source
    f=p/(name+'.cu');f.write_text(s)
    cmd=[str(f) if x==str(p/'copy_mma_stream.cu') else str(p/name) if x==str(p/'copy_mma_stream') else x for x in build]
    (p/(name+'_build_command.json')).write_text(json.dumps(cmd,indent=2))
    r=subprocess.run(cmd,capture_output=True,text=True);(p/(name+'_build.log')).write_text(r.stdout+r.stderr)
    assert r.returncode==0,r.stderr
    binary=p/name;sass=subprocess.check_output([dump,'--dump-sass',str(binary)],text=True)
    (p/(name+'.sass')).write_text(sass);xs=parse(sass);assert sass.count('Function :')==1
    pt=subprocess.check_output([dump,'--dump-ptx',str(binary)],text=True)
    assert '.entry' not in pt and '.version' not in pt
    last=max(i for i,x in enumerate(xs) if 'UTCQMMA' in x['asm'])
    branch=xs[last+1];assert branch['asm'].startswith('BRA.U ')
    begin=int(re.search(r'0x([0-9a-f]+)',branch['asm'])[1],16);end=branch['pc']+16
    body=[x for x in xs if begin<=x['pc']<end]
    cp=[x for x in body if 'UTCCP' in x['asm']];mma=[x for x in body if 'UTCQMMA' in x['asm']]
    assert len(cp)==2 and all(x['asm'].startswith('@UP2 UTCCP') for x in cp)
    assert len(mma)==8 and all(x['asm'].startswith('UTCQMMA.2CTA gdesc') for x in mma[:4])
    assert all(x['asm'].startswith('UTCQMMA.2CTA tmem') for x in mma[4:])
    assert [x for x in body if x['asm'].startswith('@')]==cp
    assert not any(x['asm'].startswith(('CALL','LDL','STL')) for x in body)
    clocks=[x for x in xs if 'SR_CLOCKLO' in x['asm']];assert len(clocks)==2
    assert clocks[0]['pc']<begin<end<clocks[1]['pc']
    # Fence syntax is verified in a PTX audit of the same source, separately
    # from the executable, which has SASS only and no PTX fallback.
    ptx_cmd=cmd[:-2]+['--ptx','-o',str(p/(name+'.audit.ptx'))]
    # Remove the existing gencode setting; emit virtual compute103a PTX.
    gi=ptx_cmd.index('-gencode');ptx_cmd[gi:gi+2]=['-arch=compute_103a']
    subprocess.run(ptx_cmd,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    ptx_text=(p/(name+'.audit.ptx')).read_text()
    assert ptx_text.count('tcgen05.fence::before_thread_sync;')==5
    assert ptx_text.count('tcgen05.fence::after_thread_sync;')==5
    info=dict(status='STATIC PASS; explicit tcgen05 synchronization, matched runtime modes',
        executable_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
        source_sha256=hashlib.sha256(f.read_bytes()).hexdigest(),
        before_after_pairs_in_source_and_ptx=5,no_ptx_fallback=True,
        body_start=hex(begin),body_end_exclusive=hex(end),instructions_per_pair=len(body),
        encoded_issue_sum=sum(max(1,(x['hi']>>41)&15) for x in body),
        copy_pcs=[hex(x['pc']) for x in cp],mma_pcs=[hex(x['pc']) for x in mma],
        clock_pcs=[hex(x['pc']) for x in clocks],operand_preparations_all_unpredicated=True,
        identical_mma_numeric_inputs_across_modes=True,native_instructions_identical=holdout)
    if holdout:assert xs==reference
    else:reference=xs
    (p/(name+('_audit.json' if holdout else '_static_audit.json'))).write_text(json.dumps(info,indent=2))
    print('ORDERED_STATIC_PASS',name,len(body),'instructions',flush=True)
raw=(p/'copy_mma_stream_ordered').read_bytes();xs=reference;ys=[]
for x in xs:
    y=dict(x)
    if 'UTCCP' in x['asm']:
        assert x['asm'].startswith('@UP2 ')
        y['lo']=(y['lo']&~(15<<12))|(15<<12);y['asm']=y['asm'].replace('@UP2 ','@!UPT ',1)
    ys.append(y)
encode=lambda a:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in a)
old=encode(xs);assert raw.count(old)==1;out=raw.replace(old,encode(ys))
assert len(raw)==len(out) and sum(a!=b for a,b in zip(raw,out))==2
f=p/'copy_mma_stream_ordered_negative';f.write_bytes(out);f.chmod(0o755)
sass=subprocess.check_output([dump,'--dump-sass',str(f)],text=True)
assert parse(sass)==ys;(p/'copy_mma_stream_ordered_negative.sass').write_text(sass)
(p/'copy_mma_stream_ordered_negative_audit.json').write_text(json.dumps(dict(
    negative_sha256=hashlib.sha256(out).hexdigest(),original_sha256=hashlib.sha256(raw).hexdigest(),
    changed_bytes=2,only_two_CP_predicates_disabled=True),indent=2))
print('ORDERED_NEGATIVE_STATIC_PASS')
