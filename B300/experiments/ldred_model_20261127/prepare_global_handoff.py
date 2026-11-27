"""Move only producer globaltimer immediately before native arrival."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
src=p/'global_handoff_probe';raw=src.read_bytes();sass=(p/'global_handoff_probe.sass').read_text()
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
ins=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,sass)]
assert all(x['pc']==i*16 for i,x in enumerate(ins))
end=next(i for i,x in enumerate(ins) if x['asm'].startswith('SYNCS.ARRIVE.TRANS64'))
start=max(i for i,x in enumerate(ins[:end]) if 'SR_GLOBALTIMERLO' in x['asm'])
assert ins[start]['asm']=='CS2R R14, SR_GLOBALTIMERLO'
assert not any(re.search(r'\bR(?:14|15)\b',x['asm']) for x in ins[start+1:end])
assert all(not re.search(r'\b(BRA|CALL|BSSY|BSYNC)\b',x['asm']) for x in ins[start+1:end])
moving={x['pc'] for x in ins[start:end]}
for x in ins:
    if re.search(r'\b(BRA|CALL|BSSY)\b',x['asm']):
        assert not set(int(v,16) for v in re.findall(r'0x([0-9a-f]+)',x['asm'])).intersection(moving)
elf=subprocess.check_output([dump,'--dump-elf',str(src)],text=True)
name=sass.split('Function : ',1)[1].splitlines()[0].strip()
meta=re.search(r'\n\.nv\.info\.'+re.escape(name)+r'\n(.*?)(?=\n\.[^\n]|\Z)',elf,re.S);assert meta
protected=[]
for attr in meta[1].split('Attribute:')[1:]:
    if 'INSTR_OFFSETS' in attr.splitlines()[0]:
        protected.extend(int(v,16) for v in re.findall(r'0x([0-9a-f]+)',attr.split('Value:',1)[1].split('\n\t<',1)[0]))
assert not moving.intersection(protected)
reloc=[l for l in elf.splitlines() if l.split() and l.split()[-1]=='.rela.text.'+name]
assert not reloc or (len(reloc)==1 and reloc[0].split()[2]=='0')
def encode(xs):return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
old=encode(ins);assert raw.count(old)==1
changed=ins[:start]+ins[start+1:end]+[ins[start]]+ins[end:]
binary=raw.replace(old,encode(changed));dest=p/'global_handoff_boundary';dest.write_bytes(binary);dest.chmod(0o755)
dis=subprocess.check_output([dump,'--dump-sass',str(dest)],text=True);(p/'global_handoff_boundary.sass').write_text(dis)
assert f'/*{ins[end-1]["pc"]:04x}*/' in dis
out=dict(status='static audit PASS; runtime and loaded checks required',function=name,
    raw_sha256=hashlib.sha256(raw).hexdigest(),patched_sha256=hashlib.sha256(binary).hexdigest(),
    old_clock_pc=hex(ins[start]['pc']),new_clock_pc=hex(ins[end-1]['pc']),arrival_pc=hex(ins[end]['pc']),
    moved_instructions=[x['asm'] for x in ins[start:end]],protected_offsets=[hex(x) for x in protected],
    text_relocations_empty=True,all_non_clock_instruction_order_preserved=True)
(p/'global_handoff_patch_audit.json').write_text(json.dumps(out,indent=2))
print('GLOBAL_HANDOFF_BOUNDARY_STATIC_PASS')
