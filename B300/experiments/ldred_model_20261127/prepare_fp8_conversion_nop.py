"""Opcode-only counter attribution control; not a performance comparison.

Pipe counters may count fully predicated-off instructions. Replace the 128
unused F2FP sites by NOP, preserve all scheduling bits, use enabled=0 golden.
"""
from pathlib import Path
import re,struct,json,hashlib,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
audit=json.loads((p/'fp8_conversion_counter_static_audit.json').read_text())
raw=(p/'fp8_conversion_counter_predicated').read_bytes()
assert hashlib.sha256(raw).hexdigest()==audit['predicated_sha256']
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
xs=parse((p/'fp8_conversion_counter_predicated.sass').read_text());ys=[];changes=[]
template=next(x for x in xs if x['pc']==0x210);assert template['asm']=='NOP'
for x in xs:
    y=dict(x)
    if 'F2FP.' in x['asm']:
        assert x['asm'].startswith('@P0 ')
        y['lo']=template['lo'];y['hi']=(x['hi']&~((1<<41)-1))|(template['hi']&((1<<41)-1));y['asm']='NOP'
        changes.append(dict(pc=hex(x['pc']),before=x['asm'],after='NOP',scheduling_bits_unchanged=True))
    ys.append(y)
assert len(changes)==128
enc=lambda rows:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in rows)
assert raw.count(enc(xs))==1
out=raw.replace(enc(xs),enc(ys));f=p/'fp8_conversion_counter_nop';f.write_bytes(out);f.chmod(0o755)
s=subprocess.check_output([dump,'--dump-sass',str(f)],text=True);(p/'fp8_conversion_counter_nop.sass').write_text(s)
assert parse(s)==ys
ptx=subprocess.check_output([dump,'--dump-ptx',str(f)],text=True);assert '.entry' not in ptx and '.version' not in ptx
(p/'fp8_conversion_counter_nop_audit.json').write_text(json.dumps(dict(status='STATIC PASS; runtime checks pending',
    original_sha256=audit['predicated_sha256'],nop_sha256=hashlib.sha256(out).hexdigest(),changes=changes,
    only_target_instruction_words_changed=True,all_scheduling_bits_unchanged=True,no_code_motion=True,no_ptx_fallback=True,
    enabled_zero_expected='Identical full output to conversion-predicated-off arm',
    enabled_one_expected='Intentional missing-conversion control must fail host golden',
    timing_used=False),indent=2)+'\n')
print('FP8_CONVERSION_NOP_STATIC_PASS',flush=True)
