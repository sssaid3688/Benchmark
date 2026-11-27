"""Isolate UTCBAR read-scoreboard release with a single-bit end-clock control."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
raw=(p/'mma_commit_read_probe').read_bytes();sass=(p/'mma_commit_read_probe.sass').read_text()
elf=subprocess.check_output([dump,'--dump-elf',str(p/'mma_commit_read_probe')],text=True)
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def parse(s):return [dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
def encode(xs):return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
early=raw;wait=raw;changes=[]
for part in sass.split('Function : ')[1:]:
    name=part.splitlines()[0].strip();ins=parse(part)
    clocks=[i for i,x in enumerate(ins) if 'SR_CLOCKLO' in x['asm']];assert len(clocks)==5
    a,b=clocks[2:4];c=next(i for i,x in enumerate(ins) if x['asm'].startswith('UTCBAR.2CTA'))
    assert a<c<b and ins[a]['asm']=='CS2R R4, SR_CLOCKLO' and ins[b]['asm']=='CS2R R6, SR_CLOCKLO'
    assert not any(re.search(r'\bR(?:4|5)\b',x['asm']) for x in ins[a+1:c])
    assert not any(re.search(r'\b(BRA|BSSY|BSYNC|UTCQMMA)\b',x['asm']) for x in ins[a+1:c])
    moving={x['pc'] for x in ins[a:c]}
    for x in ins:
        if re.search(r'\b(BRA|BSSY|CALL)\b',x['asm']):
            assert not set(int(v,16) for v in re.findall(r'0x([0-9a-f]+)',x['asm'])).intersection(moving)
    meta=re.search(r'\n\.nv\.info\.'+re.escape(name)+r'\n(.*?)(?=\n\.[^\n]|\Z)',elf,re.S);assert meta
    protected=[]
    for attr in meta[1].split('Attribute:')[1:]:
        if 'INSTR_OFFSETS' in attr.splitlines()[0]:protected.extend(int(v,16) for v in re.findall(r'0x([0-9a-f]+)',attr.split('Value:',1)[1].split('\n\t<',1)[0]))
    assert not moving.intersection(protected)
    reloc=[l for l in elf.splitlines() if l.split() and l.split()[-1]=='.rela.text.'+name]
    assert not reloc or (len(reloc)==1 and reloc[0].split()[2]=='0')
    tag=(ins[c]['hi']>>49)&7;assert tag<6 and (ins[b]['hi']>>52)&63==0
    assert all((x['hi']>>46)&7!=tag and (x['hi']>>49)&7!=tag for x in ins[c+1:b])
    assert all(x['pc']==i*16 for i,x in enumerate(ins))
    needle=encode(ins);assert raw.count(needle)==1
    code=[dict(x) for x in ins[:a]+ins[a+1:c]+[ins[a]]+ins[c:]]
    early=early.replace(needle,encode(code));code[b]['hi']|=1<<(52+tag);wait=wait.replace(needle,encode(code))
    changes.append(dict(function=name,old_start_pc=hex(ins[a]['pc']),start_pc=hex(ins[c-1]['pc']),
        commit_pc=hex(ins[c]['pc']),end_pc=hex(ins[b]['pc']),read_tag=tag,
        protected_offsets=[hex(x) for x in protected],start_to_commit_stall=(ins[a]['hi']>>41)&15))
assert len(changes)==8
different=[i for i,(x,y) in enumerate(zip(early,wait)) if x!=y]
assert len(different)==8 and all((early[i]^wait[i]).bit_count()==1 for i in different)
for tag,binary in [('early',early),('wait',wait)]:
    f=p/f'mma_commit_read_{tag}';f.write_bytes(binary);f.chmod(0o755)
    (p/f'mma_commit_read_{tag}.sass').write_text(subprocess.check_output([dump,'--dump-sass',str(f)],text=True))
out=dict(status='static audit PASS; runtime and loaded verification required',changes=changes,
    raw_sha256=hashlib.sha256(raw).hexdigest(),early_sha256=hashlib.sha256(early).hexdigest(),
    wait_sha256=hashlib.sha256(wait).hexdigest(),early_wait_differing_bits=8,
    interpretation='Only end-clock wait on original UTCBAR read scoreboard differs; full MMA/output completion still checked')
(p/'mma_commit_read_patch_audit.json').write_text(json.dumps(out,indent=2))
print('MMA_COMMIT_READ_STATIC_PASS',len(changes))
