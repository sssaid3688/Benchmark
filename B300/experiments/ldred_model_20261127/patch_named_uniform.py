"""Isolate native BRA.U pending-barrier gating; never patch production FA.

PTX bra.uni still generated P-predicate BRA. Experimental native modules use
the verified BRA.U encoding and fixed UPT/!UPT matching the host gate filter.
Disassembly must show exactly the desired branch and original target.
"""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
src=p/'named_uniform.uni.cubin';raw=src.read_bytes()
sass=subprocess.check_output([dump,'--dump-sass',str(src)],text=True)
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def parse(s):return [dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
ins=parse(sass);assert all(x['pc']==i*16 for i,x in enumerate(ins))
b=next(i for i,x in enumerate(ins) if x['asm'].startswith('BAR.SYNC') and '0x3,' in x['asm'])
assert 'SR_CLOCKLO' in ins[b-2]['asm'] and ins[b-1]['asm']=='WARPSYNC.ALL'
branch=ins[b+1];assert re.match(r'@!P\d+ BRA ',branch['asm']),branch
target=int(re.findall(r'0x([0-9a-f]+)',branch['asm'])[-1],16);t=target//16
assert ins[t]['asm']=='LOP3.LUT R14, RZ, R14, RZ, 0x33, !PT' and ins[t+1]['asm']=='CS2R R6, SR_CLOCKLO'
assert ins[b-2]['asm']=='CS2R R4, SR_CLOCKLO'
# The arithmetic complement touches R14 only; clock writes R6:R7.
# WARPSYNC has no register operands, so start R4:R5 rotation has no RAW/WAR hazard.
assert 'SR_CLOCKLO' in ins[b+2]['asm']
assert (branch['hi']>>52)&63==0
elf=subprocess.check_output([dump,'--dump-elf',str(src)],text=True)
name=sass.split('Function : ',1)[1].splitlines()[0].strip()
meta=re.search(r'\n\.nv\.info\.'+re.escape(name)+r'\n(.*?)(?=\n\.[^\n]|\Z)',elf,re.S);assert meta
offsets=[]
for attr in meta[1].split('Attribute:')[1:]:
    if 'INSTR_OFFSETS' in attr.splitlines()[0]:
        offsets.extend(int(v,16) for v in re.findall(r'0x([0-9a-f]+)',attr.split('Value:',1)[1].split('\n\t<',1)[0]))
moving={ins[b-2]['pc'],ins[b-1]['pc'],target,target+16}
assert not moving.intersection(offsets),(moving,offsets)
for x in ins:
    if re.search(r'\b(BRA|BSSY|CALL)\b',x['asm']):
        targets=[int(v,16) for v in re.findall(r'0x([0-9a-f]+)',x['asm'])]
        assert not set(targets).intersection({ins[b-1]['pc'],target+16}),x
reloc=[line for line in elf.splitlines() if line.split() and line.split()[-1]=='.rela.text.'+name]
assert len(reloc)==1 and reloc[0].split()[2]=='0'
# Check the positive relative-offset encoding against ALL matching production
# BRA.U examples, before using it in the independent test module.
native=parse((p/'ldred32.sass').read_text());examples=[]
for x in native:
    m=re.match(r'BRA.U (!?)UP(\d), 0x([0-9a-f]+)',x['asm'])
    if not m:continue
    delta=int(m[3],16)-x['pc']-16
    if delta<0:continue
    predicate=int(m[2])+(8 if m[1] else 0)
    encoded=0x100007547|((delta&1023)<<14)|((delta>>10)<<34)|(predicate<<24)
    assert x['lo']==encoded,(x,hex(encoded))
    assert (x['hi']&0xffffffff)==0x0b800000
    examples.append(x['pc'])
assert len(examples)>=10
def encode(seq):return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in seq)
needle=encode(ins);assert raw.count(needle)==1;at=raw.index(needle)
changed=[dict(x) for x in ins]
changed[b-2],changed[b-1]=changed[b-1],changed[b-2]
changed[t],changed[t+1]=changed[t+1],changed[t]
variants={}
for tag,gate in [('p_control',None),('u_not_taken',1),('u_taken',0)]:
    code=[dict(x) for x in changed]
    if gate is not None:
        delta=target-branch['pc']-16;assert 0<=delta<1024
        code[b+1]['lo']=0x100007547|((delta&1023)<<14)|((delta>>10)<<34)|((15 if gate else 7)<<24)
        code[b+1]['hi']=(branch['hi']&0xffffffff00000000)|0x0b800000
    binary=raw[:at]+encode(code)+raw[at+len(needle):]
    f=p/f'named_uniform_{tag}.cubin';f.write_bytes(binary)
    dis=subprocess.check_output([dump,'--dump-sass',str(f)],text=True)
    (p/f'named_uniform_{tag}.sass').write_text(dis)
    decoded=parse(dis);assert encode(decoded)==encode(code)
    if gate is not None:
        desired=f'BRA.U {"!UPT" if gate else "UPT"}, {hex(target)}'
        assert decoded[b+1]['asm']==desired,(decoded[b+1]['asm'],desired)
        assert sum(a['lo']!=z['lo'] or a['hi']!=z['hi'] for a,z in zip(code,changed))==1
    variants[tag]=dict(sha256=hashlib.sha256(binary).hexdigest(),gate_filter=gate,branch=decoded[b+1]['asm'])
result=dict(status='static audit passed; runtime data and loaded-code checks still required',
    original_sha256=hashlib.sha256(raw).hexdigest(),variants=variants,
    start_pc=hex(ins[b-1]['pc']),bar_pc=hex(ins[b]['pc']),branch_pc=hex(branch['pc']),
    true_clock_pc=hex(ins[b+2]['pc']),false_clock_pc=hex(target),
    native_positive_branch_encoding_examples=len(examples),
    protected_runtime_offsets=[hex(x) for x in offsets],text_relocations_empty=True,
    changes='All variants rotate start clock past WARPSYNC and false-path clock before independent R14 complement. U variants additionally replace only the branch instruction, preserving target/stall/yield.',
    limits=['Fixed UPT/!UPT tests native uniform-branch opcode but not a variable-UP dependency',
        'Host must filter gate1 for u_not_taken and gate0 for u_taken',
        'Default original P branch tested as a control',
        'No production FA modified; no model parameter accepted before checks'])
(p/'named_uniform_patch_audit.json').write_text(json.dumps(result,indent=2))
print('NAMED_UNIFORM_STATIC_PATCH_AUDIT',len(examples),flush=True)
