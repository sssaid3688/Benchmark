"""Native store/wait boundary; early/wait differ in exactly one bit/kernel."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent
dump='/usr/local/cuda-13.0/bin/cuobjdump'
raw=(p/'tmem_store_boundary').read_bytes()
sass=(p/'tmem_store_boundary.sass').read_text()
elf=subprocess.check_output([dump,'--dump-elf',str(p/'tmem_store_boundary')],text=True)
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def encode(xs):return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
early=raw;wait=raw;changes=[]
for part in sass.split('Function : ')[1:]:
    name=part.splitlines()[0].strip()
    ins=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,part)]
    clocks=[i for i,x in enumerate(ins) if 'SR_CLOCKLO' in x['asm']]
    stores=[i for i,x in enumerate(ins) if x['asm'].startswith('STTM')]
    assert len(clocks)==2 and len(stores)==1
    a,b=clocks;c=stores[0];f=c+1
    assert a<c<f<b and ins[f]['asm']=='FENCE.VIEW.ASYNC.T'
    assert b==f+1
    start_reg=int(re.search(r'CS2R R(\d+),',ins[a]['asm'])[1])
    assert not any(re.search(r'\bR(?:'+str(start_reg)+'|'+str(start_reg+1)+r')\b',x['asm']) for x in ins[a+1:c])
    assert [x['asm'].split()[0] for x in ins[a+1:c]]==['WARPSYNC.ALL','R2UR']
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
    tag=(ins[f]['hi']>>46)&7;original_wait=(ins[b]['hi']>>52)&63
    assert tag<6 and not original_wait&(1<<tag)
    # Preserve all original operand-read waits, including the end-clock's
    # register alias with wide stores. Only add the wait::st completion tag.
    assert all(x['pc']==i*16 for i,x in enumerate(ins))
    needle=encode(ins);assert raw.count(needle)==1
    code=[dict(x) for x in ins[:a]+ins[a+1:c]+[ins[a]]+ins[c:]]
    early=early.replace(needle,encode(code));code[b]['hi']|=1<<(52+tag)
    wait=wait.replace(needle,encode(code))
    changes.append(dict(function=name,start_pc=hex(ins[c-1]['pc']),store_pc=hex(ins[c]['pc']),
                        fence_pc=hex(ins[f]['pc']),end_pc=hex(ins[b]['pc']),fence_tag=tag,
                        original_end_wait=original_wait,start_to_store_stall=(ins[a]['hi']>>41)&15))
assert len(changes)==3
diff=[i for i,(x,y) in enumerate(zip(early,wait)) if x!=y]
assert len(diff)==3 and all((early[i]^wait[i]).bit_count()==1 for i in diff)
for tag,binary in [('early',early),('wait',wait)]:
    f=p/f'tmem_store_boundary_{tag}';f.write_bytes(binary);f.chmod(0o755)
    (p/f'tmem_store_boundary_{tag}.sass').write_text(subprocess.check_output([dump,'--dump-sass',str(f)],text=True))
audit=dict(status='static PASS; runtime required',changes=changes,early_wait_differing_bits=3,
           raw_sha256=hashlib.sha256(raw).hexdigest(),early_sha256=hashlib.sha256(early).hexdigest(),
           wait_sha256=hashlib.sha256(wait).hexdigest(),
           note='Original end-clock waits are recorded per kernel and retained. Depending on register allocation, the early clock can already wait on source reads. Added fence-tag wait is the only arm difference; this alone does not prove a store completion timestamp.')
(p/'tmem_store_boundary_patch_audit.json').write_text(json.dumps(audit,indent=2))
print('TMEM_STORE_BOUNDARY_STATIC_PASS')
