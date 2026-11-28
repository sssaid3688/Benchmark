"""Restore a real runtime CVT predicate after ptxas chose unconditional CVT+SEL.

Both runtime arms use the same patched executable. Exactly 128 predicate
nibbles change vs the original; operand setup, feedback, SELs and stalls stay.
"""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
source=p/'fp8_conversion_counter.cu';binary=p/'fp8_conversion_counter'
raw=binary.read_bytes();s=(p/'fp8_conversion_counter.sass').read_text()
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda text:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,text)]
xs=parse(s);assert all(x['pc']==j*16 for j,x in enumerate(xs))
assert len(s.split('Function : '))==2
assert next(x['asm'] for x in xs if x['pc']==0x220)=='ISETP.NE.U32.AND P0, PT, RZ, UR6, PT'
assert next(x['asm'] for x in xs if x['pc']==0x200)=='LDCU UR6, c[0x0][0x394]'
assert next(x['asm'] for x in xs if x['pc']==0x2140)=='ISETP.NE.AND P0, PT, R11, RZ, PT'
loop=[x for x in xs if 0x220<=x['pc']<=0x2250]
assert sum(x['asm'].startswith('F2FP.') for x in loop)==128
assert sum(x['asm'].startswith('SEL ') and x['asm'].endswith(', P0') for x in loop)==128
assert all('P0' not in x['asm'].split(',')[0] for x in xs if 0x230<=x['pc']<0x2140)
assert not any(x['asm'].startswith(('LDL','STL','CALL')) for x in xs)
ys=[];changed=[]
for x in xs:
    y=dict(x)
    if x['asm'].startswith('F2FP.'):
        assert 0x240<=x['pc']<0x2140 and (x['lo']>>12)&15==7
        y['lo']=x['lo']&~(15<<12);y['asm']='@P0 '+x['asm'];changed.append(hex(x['pc']))
    ys.append(y)
enc=lambda rows:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in rows)
old=enc(xs);assert raw.count(old)==1;out=raw.replace(old,enc(ys))
assert len(raw)==len(out) and sum(a!=b for a,b in zip(raw,out))==128
f=p/'fp8_conversion_counter_predicated';f.write_bytes(out);f.chmod(0o755)
got=subprocess.check_output([dump,'--dump-sass',str(f)],text=True)
(p/'fp8_conversion_counter_predicated.sass').write_text(got)
assert parse(got)==ys
ptx=subprocess.check_output([dump,'--dump-ptx',str(f)],text=True)
assert '.entry' not in ptx and '.version' not in ptx
audit=dict(status='STATIC PASS; runtime golden and hardware-counter checks pending',
    source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),original_sha256=hashlib.sha256(raw).hexdigest(),
    predicated_sha256=hashlib.sha256(out).hexdigest(),changed_pcs=changed,changed_bytes=128,
    only_CVT_predicate_bits_changed=True,no_code_motion=True,all_control_words_unchanged=True,no_ptx_fallback=True,
    active_warps=4,conversion_sites_per_loop=128,loop_start='0x220',loop_backedge='0x2250',
    common_feedback='128 SEL +128 PRMT +128 LOP3 per loop; all identical across runtime arms',
    inference_scope='Attribute executed F2FP to hardware counters; not a conversion latency or throughput probe',
    original_compiler_behavior='Source predicate compiled into unconditional F2FP plus SEL; original not valid as execution on/off counter control')
(p/'fp8_conversion_counter_static_audit.json').write_text(json.dumps(audit,indent=2)+'\n')
print('FP8_CONVERSION_COUNTER_STATIC_PASS',flush=True)
