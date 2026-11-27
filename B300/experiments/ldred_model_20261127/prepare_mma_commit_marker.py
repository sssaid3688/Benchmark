"""Mark only the first native failure branch; marker timings are diagnostic.
Adds 2^63 to the saved start timestamp, which toggles the high elapsed bit.
No added instruction executes if the original first try-wait succeeds.
"""
from pathlib import Path
import re,struct,json,hashlib,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def parse(s):return [dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
raw=(p/'mma_commit_marker_matched').read_bytes();s=(p/'mma_commit_marker_matched.sass').read_text();xs=parse(s);d={x['pc']:x for x in xs}
assert d[0x3f00]['asm']=='CS2R R4, SR_CLOCKLO'
assert not any(re.search(r'\bR5\b',x['asm']) for x in xs if 0x3f00<x['pc']<0x47b0)
assert d[0x4780]['asm']=='@!P1 BRA 0x6570'
assert d[0x6e60]['asm']==d[0x6e70]['asm']=='NOP'
for x in xs:
 if re.search(r'\b(BRA|BSSY|CALL)\b',x['asm']):assert not set(int(t,16) for t in re.findall(r'0x([0-9a-f]+)',x['asm'])).intersection((0x6e60,0x6e70))
name=s.split('Function : ')[1].splitlines()[0].strip();elf=subprocess.check_output([dump,'--dump-elf',str(p/'mma_commit_marker_matched')],text=True)
meta=re.search(r'\n\.nv\.info\.'+re.escape(name)+r'\n(.*?)(?=\n\.[^\n]|\Z)',elf,re.S);assert meta
for item in meta[1].split('Attribute:')[1:]:
 if 'INSTR_OFFSETS' in item.splitlines()[0]:assert not set(int(x,16) for x in re.findall(r'0x([0-9a-f]+)',item.split('Value:',1)[1].split('\n\t<',1)[0])).intersection((0x6e60,0x6e70))
def branch(x,pc,target):
 delta=target-(pc+16);y=dict(x,pc=pc)
 y['lo']=(x['lo']&~((0xff<<16)|(0xfffffffc<<32)))|(((delta>>2)&0xff)<<16)|(((delta>>8)&0xfffffffc)<<32)
 y['hi']=(x['hi']&~0x3ffff)|(0x3ffff if delta<0 else 0)
 return y
inc=next(x for x in parse((p/'tmem_publish_boundary.sass').read_text()) if x['asm']=='IADD3 R31, PT, PT, R31, 0x1, RZ')
inc=dict(inc,pc=0x6e60);inc['lo']=(inc['lo']&0xffff)|(5<<16)|(5<<24)|(0x80000000<<32);inc['hi']=(inc['hi']&~(15<<41))|(5<<41)
plain=next(x for x in xs if x['asm'].startswith('BRA 0x'))
ys=[dict(x) for x in xs];ys[0x4780//16]=branch(d[0x4780],0x4780,0x6e60);ys[0x6e60//16]=inc;ys[0x6e70//16]=branch(plain,0x6e70,0x6570)
enc=lambda a:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in a)
old=enc(xs);assert raw.count(old)==1;new=raw.replace(old,enc(ys));f=p/'mma_commit_marker_native';f.write_bytes(new);f.chmod(0o755)
out=subprocess.check_output([dump,'--dump-sass',str(f)],text=True);(p/'mma_commit_marker_native.sass').write_text(out);z={x['pc']:x for x in parse(out)}
assert z[0x4780]['asm']=='@!P1 BRA 0x6e60'
assert z[0x6e60]['asm'] in ('IADD3 R5, PT, PT, R5, -0x80000000, RZ','IADD3 R5, PT, PT, R5, 0x80000000, RZ'),z[0x6e60]
assert z[0x6e70]['asm']=='BRA 0x6570'
for x in xs:
 if x['pc'] not in (0x4780,0x6e60,0x6e70):assert z[x['pc']]['lo']==x['lo'] and z[x['pc']]['hi']==x['hi']
(p/'mma_commit_marker_native_audit.json').write_text(json.dumps(dict(status='STATIC PASS; runtime marker and data checks required',marker_sha256=hashlib.sha256(new).hexdigest(),base_sha256=hashlib.sha256(raw).hexdigest(),changed_pcs=['0x4780','0x6e60','0x6e70'],saved_start_upper_register='R5',marker='elapsed bit63',direct_success_path_unchanged=True,marker_timing_is_not_latency_data=True),indent=2));print('COMMIT_NATIVE_MARKER_PASS')
