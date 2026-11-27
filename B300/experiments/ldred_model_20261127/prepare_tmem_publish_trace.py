"""Move only the same-SM producer clock immediately before native STTM.x16."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
raw=(p/'tmem_publish_trace').read_bytes();sass=(p/'tmem_publish_trace.sass').read_text()
parts=sass.split('Function : ')[1:];assert len(parts)==1
name=parts[0].splitlines()[0].strip()
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
ins=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,sass)]
assert all(x['pc']==i*16 for i,x in enumerate(ins))
stores=[i for i,x in enumerate(ins) if x['asm'].startswith('STTM.x16')];assert len(stores)==1
c=stores[0];clocks=[i for i,x in enumerate(ins) if 'SR_CLOCKLO' in x['asm']];assert len(clocks)==4
a=max(i for i in clocks if i<c)
assert ins[c+1]['asm']=='FENCE.VIEW.ASYNC.T' and ins[c+2]['asm'].startswith('SYNCS.ARRIVE.TRANS64.RED.A1T0')
reg=int(re.search(r'CS2R R(\d+),',ins[a]['asm'])[1])
moving={x['pc'] for x in ins[a:c]}
for x in ins[a+1:c]:
    assert not re.search(r'\bR(?:'+str(reg)+'|'+str(reg+1)+r')\b',x['asm']),x
    assert not re.search(r'\b(BRA|BSSY|BSYNC|CALL|RET|EXIT)\b',x['asm']),x
for x in ins:
    if re.search(r'\b(BRA|BSSY|CALL)\b',x['asm']):
        assert not set(int(v,16) for v in re.findall(r'0x([0-9a-f]+)',x['asm'])).intersection(moving)
elf=subprocess.check_output([dump,'--dump-elf',str(p/'tmem_publish_trace')],text=True)
meta=re.search(r'\n\.nv\.info\.'+re.escape(name)+r'\n(.*?)(?=\n\.[^\n]|\Z)',elf,re.S);assert meta
protected=[]
for attr in meta[1].split('Attribute:')[1:]:
    if 'INSTR_OFFSETS' in attr.splitlines()[0]:protected.extend(int(v,16) for v in re.findall(r'0x([0-9a-f]+)',attr.split('Value:',1)[1].split('\n\t<',1)[0]))
assert not moving.intersection(protected)
reloc=[l for l in elf.splitlines() if l.split() and l.split()[-1]=='.rela.text.'+name]
assert not reloc or (len(reloc)==1 and reloc[0].split()[2]=='0')
def encode(xs):return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
needle=encode(ins);assert raw.count(needle)==1
# Preserve the removed clock's complete encoded issue interval before the
# first moved instruction. Otherwise predicate/address dependencies crossing
# the old clock can execute too early even if the clock GPRs are disjoint.
clock_stall=(ins[a]['hi']>>41)&15
prior_stall=(ins[a-1]['hi']>>41)&15
assert 0 < clock_stall and prior_stall+clock_stall<=15
assert ((ins[a]['hi']>>52)&63)==0 and ((ins[a]['hi']>>46)&7)==7 and ((ins[a]['hi']>>49)&7)==7
prior=dict(ins[a-1]);prior['hi']=(prior['hi']&~(15<<41))|((prior_stall+clock_stall)<<41)
patched=ins[:a-1]+[prior]+ins[a+1:c]+[ins[a]]+ins[c:]
new=raw.replace(needle,encode(patched))
f=p/'tmem_publish_trace_boundary';f.write_bytes(new);f.chmod(0o755)
dis=subprocess.check_output([dump,'--dump-sass',str(f)],text=True);(p/'tmem_publish_trace_boundary.sass').write_text(dis)
ptx=subprocess.check_output([dump,'--dump-ptx',str(f)],text=True);assert '.version' not in ptx and '.entry' not in ptx
out=dict(status='static PASS; runtime and endpoint interpretation required',function=name,
    original_sha256=hashlib.sha256(raw).hexdigest(),patched_sha256=hashlib.sha256(new).hexdigest(),
    old_clock_pc=hex(ins[a]['pc']),start_pc=hex(ins[c-1]['pc']),store_pc=hex(ins[c]['pc']),
    fence_pc=hex(ins[c+1]['pc']),arrival_pc=hex(ins[c+2]['pc']),
    start_to_store_stall=(ins[a]['hi']>>41)&15,
    consumer_clock_pc=hex(ins[clocks[0]]['pc']),
    all_non_clock_instruction_order_preserved=True,has_embedded_ptx=False,
    preserved_old_interval=dict(pc=hex(ins[a-1]['pc']),old_stall=prior_stall,new_stall=prior_stall+clock_stall),
    producer_sequence=[x['asm'] for x in ins[c:c+3]],
    consumer_exit_note='Consumer wait success paths and encoded exit overhead must be audited for this exact binary; no pure latency inferred.',
    limitations=['Only same-CTA local publication measured; peer rank1 remains outside timing','1/4/8 producer warps, one consumer warp12','No store/fence pure latency is extracted','No NCU source instrumentation'])
(p/'tmem_publish_trace_patch_audit.json').write_text(json.dumps(out,indent=2))
print('TMEM_PUBLISH_STATIC_PASS')
