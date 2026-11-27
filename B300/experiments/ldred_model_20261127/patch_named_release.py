"""Place first stamp immediately before BAR; audit end read-scoreboard control."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
src=p/'named_release_probe';raw=src.read_bytes()
sass=subprocess.check_output([dump,'--dump-sass',str(src)],text=True)
elf=subprocess.check_output([dump,'--dump-elf',str(src)],text=True)
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parts=sass.split('Function : ')[1:];assert len(parts)==1
name=parts[0].splitlines()[0].strip()
ins=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,parts[0])]
b=next(i for i,x in enumerate(ins) if x['asm'].startswith('BAR.SYNC') and '0x3,' in x['asm'])
a=b-2;assert 'SR_CLOCKLO' in ins[a]['asm'] and ins[a+1]['asm']=='WARPSYNC.ALL'
assert 'SR_CLOCKLO' in ins[b+1]['asm']
lo,hi=ins[a]['pc'],ins[b]['pc']
for x in ins:
    if re.search(r'\b(BRA|BSSY|CALL)\b',x['asm']):
        assert not any(lo<int(t,16)<hi for t in re.findall(r'0x([0-9a-f]+)',x['asm']))
metadata=re.search(r'\n\.nv\.info\.'+re.escape(name)+r'\n(.*?)(?=\n\.[^\n]|\Z)',elf,re.S);assert metadata
offsets=[]
for attr in metadata[1].split('Attribute:')[1:]:
    if 'INSTR_OFFSETS' in attr.splitlines()[0]:
        value=attr.split('Value:',1)[1].split('\n\t<',1)[0]
        offsets.extend(int(t,16) for t in re.findall(r'0x([0-9a-f]+)',value))
assert not any(lo<=x<hi for x in offsets),(offsets,lo,hi)
reloc=[line for line in elf.splitlines() if line.split() and line.split()[-1]=='.rela.text.'+name]
assert len(reloc)==1 and reloc[0].split()[2]=='0'
def encode(seq):return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in seq)
needle=encode(ins);assert raw.count(needle)==1;at=raw.index(needle)
rotated=ins[:a]+[ins[a+1],ins[a]]+ins[b:]
rd=(ins[b]['hi']>>49)&7;assert rd<6
stop=ins[b+1];assert (stop['hi']>>52)&63==0
variants={};hashes={}
for wait in (False,True):
    changed=[dict(x) for x in rotated]
    if wait:changed[b+1]['hi']|=1<<(52+rd)
    new=raw[:at]+encode(changed)+raw[at+len(needle):]
    tag='wait' if wait else 'early';dest=p/f'named_release_{tag}';dest.write_bytes(new);dest.chmod(src.stat().st_mode)
    dis=subprocess.check_output([dump,'--dump-sass',str(dest)],text=True)
    (p/f'named_release_{tag}.sass').write_text(dis)
    actual=b''.join(struct.pack('<QQ',int(m[3],16),int(m[4],16)) for m in re.finditer(pat,dis))
    assert actual==encode(changed)
    variants[tag]=new;hashes[tag]=hashlib.sha256(new).hexdigest()
diff=[i for i,(a,b) in enumerate(zip(variants['early'],variants['wait'])) if a!=b];assert len(diff)==1
# A constant-memory load is blocked by the pending deferred barrier.
# Move the end stamp after its ISSUE, without adding a data-completion wait.
# Keep all computation unchanged; register/metadata/branch checks below.
gate=ins[b+2];assert 'LDC.64 R8,' in gate['asm'] and 'CS2R R6,' in stop['asm']
assert not any(ins[b+1]['pc']<=v<=gate['pc'] for v in offsets)
for x in ins:
    if re.search(r'\b(BRA|BSSY|CALL)\b',x['asm']):
        assert not any(ins[b+1]['pc']<=int(t,16)<=gate['pc'] for t in re.findall(r'0x([0-9a-f]+)',x['asm']))
changed=[dict(x) for x in rotated];changed[b+1],changed[b+2]=changed[b+2],changed[b+1]
new=raw[:at]+encode(changed)+raw[at+len(needle):]
dest=p/'named_release_gate';dest.write_bytes(new);dest.chmod(src.stat().st_mode)
dis=subprocess.check_output([dump,'--dump-sass',str(dest)],text=True)
(p/'named_release_gate.sass').write_text(dis)
actual=b''.join(struct.pack('<QQ',int(m[3],16),int(m[4],16)) for m in re.finditer(pat,dis));assert actual==encode(changed)
hashes['gate']=hashlib.sha256(new).hexdigest()
# Observable shared-load completion is a stronger boundary than an independent
# clock or LDC issue. This includes LDS latency and is labelled composite.
lds=ins[b+3];assert lds['asm'].startswith('LDS R14,')
assert not any(ins[b+1]['pc']<=v<=lds['pc'] for v in offsets)
for x in ins:
    if re.search(r'\b(BRA|BSSY|CALL)\b',x['asm']):
        assert not any(ins[b+1]['pc']<=int(t,16)<=lds['pc'] for t in re.findall(r'0x([0-9a-f]+)',x['asm']))
wr=(lds['hi']>>46)&7;assert wr<6
changed=[dict(x) for x in rotated]
changed[b+1:b+4]=[dict(gate),dict(lds),dict(stop)]
changed[b+3]['hi']|=1<<(52+wr)
new=raw[:at]+encode(changed)+raw[at+len(needle):]
dest=p/'named_release_lds';dest.write_bytes(new);dest.chmod(src.stat().st_mode)
dis=subprocess.check_output([dump,'--dump-sass',str(dest)],text=True)
(p/'named_release_lds.sass').write_text(dis)
actual=b''.join(struct.pack('<QQ',int(m[3],16),int(m[4],16)) for m in re.finditer(pat,dis));assert actual==encode(changed)
hashes['lds']=hashlib.sha256(new).hexdigest()
audit=dict(original_sha256=hashlib.sha256(raw).hexdigest(),hashes=hashes,function=name,
    start_pc=hex(hi-16),barrier_pc=hex(hi),stop_pc=hex(stop['pc']),read_barrier=rd,
    start_encoded_delay=(ins[a]['hi']>>41)&15,early_to_wait_differing_bytes=diff,
    intervention='Both rotate only CS2R/WARPSYNC. The pair differs only by the end clock read-scoreboard wait bit.',
    note='BAR.SYNC.DEFER_BLOCKING may impose warp blocking beyond its encoded read barrier; measured control decides, not assumed.',
    protected_metadata_offsets=[hex(x) for x in offsets],
    gate_variant=dict(gate_pc=hex(stop['pc']),stop_pc=hex(gate['pc']),gate_instruction=gate['asm'],
        gate_to_stop_encoded_delay=(gate['hi']>>41)&15,
        intervention='Only rotate the existing stop clock after the next existing LDC.64; no instructions added or removed.',
        source='https://arxiv.org/html/2611.24437v1#S3',
        limitation='Attempt only: runtime completion validation rejected LDC issue as a boundary on this binary.'),
    lds_variant=dict(ldc_pc=hex(stop['pc']),lds_pc=hex(gate['pc']),stop_pc=hex(lds['pc']),
        lds_write_barrier=wr,end_clock_wait_mask=1<<wr,
        intervention='Rotate existing end clock after LDC+LDS and wait on the existing LDS write scoreboard.',
        limitation='BAR release + shared-load completion composite, not pure named-barrier latency.'))
(p/'named_release_patch_audit.json').write_text(json.dumps(audit,indent=2))
print('NAMED_RELEASE_PAIR_AUDITED',json.dumps(audit),flush=True)
