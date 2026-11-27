"""Non-perturbing first-path diagnostic: count only entries to native fallback.
Reuses the existing per-thread arrival counter R31; producer counts are unchanged.
If the original direct success path is taken, no added instruction is executed.
"""
from pathlib import Path
import re,struct,json,hashlib,subprocess
p=Path(__file__).resolve().parent
dump='/usr/local/cuda-13.0/bin/cuobjdump'
s=(p/'tmem_publish_boundary.sass').read_text();raw=(p/'tmem_publish_boundary').read_bytes()
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
xs=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
d={x['pc']:x for x in xs}
assert d[0x1070]['asm']=='@!P1 BRA 0x3b00'
assert d[0x12d0]['asm']=='IADD3 R31, PT, PT, R31, 0x1, RZ'
assert d[0x2f90]['asm']=='STG.E desc[UR36][R4.64], R31'
assert d[0x3b40]['asm']=='BRA 0x1080'
assert all(d[pc]['asm']=='NOP' for pc in (0x43d0,0x43e0))
assert [x['pc'] for x in xs if re.search(r'\bR31\b',x['asm'])]==[0xac0,0xc20,0x12d0,0x2f90]
for x in xs:
 if re.search(r'\b(BRA|BSSY|CALL)\b',x['asm']):
  assert not set(int(t,16) for t in re.findall(r'0x([0-9a-f]+)',x['asm'])).intersection((0x43d0,0x43e0))
def branch(x,pc,target):
 delta=target-(pc+16);assert delta%16==0
 y=dict(x,pc=pc)
 y['lo']=(x['lo']&~((0xff<<16)|(0xfffffffc<<32)))|(((delta>>2)&0xff)<<16)|(((delta>>8)&0xfffffffc)<<32)
 return y
old=b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs);assert raw.count(old)==1
newxs=[dict(x) for x in xs]
newxs[0x1070//16]=branch(d[0x1070],0x1070,0x43d0)
inc=dict(d[0x12d0],pc=0x43d0);inc['hi']=(inc['hi']&~(15<<41))|(5<<41)
newxs[0x43d0//16]=inc
newxs[0x43e0//16]=branch(d[0x3b40],0x43e0,0x3b00)
new=raw.replace(old,b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in newxs))
f=p/'tmem_publish_native_path';f.write_bytes(new);f.chmod(0o755)
out=subprocess.check_output([dump,'--dump-sass',str(f)],text=True);(p/'tmem_publish_native_path.sass').write_text(out)
ys={int(m[1],16):m[2].strip() for m in re.finditer(pat,out)}
assert ys[0x1070]=='@!P1 BRA 0x43d0'
assert ys[0x43d0]=='IADD3 R31, PT, PT, R31, 0x1, RZ'
assert ys[0x43e0]=='BRA 0x3b00'
a=dict(status='static PASS; runtime expects all consumer counters zero',original_sha256=hashlib.sha256(raw).hexdigest(),patched_sha256=hashlib.sha256(new).hexdigest(),changed_pcs=['0x1070','0x43d0','0x43e0'],marker_register='R31',marker_scope='native first false branch; not merely PTX try_wait timeout',direct_success_path_unchanged=True,limitations=['If fallback is taken its timing changes; no fallback-arm timing may be used','Host correctness check rejects any nonzero consumer counter'])
(p/'tmem_publish_native_path_audit.json').write_text(json.dumps(a,indent=2));print('NATIVE_PATH_PATCH_PASS')
