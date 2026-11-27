"""Controlled native branch scaffold. No FA code or production binary changes."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
raw=(p/'uniform_branch.raw.cubin').read_bytes()
sass=(p/'uniform_branch.raw.sass').read_text()
elf=subprocess.check_output([dump,'--dump-elf',str(p/'uniform_branch.raw.cubin')],text=True)
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def parse(s):return [dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
def encode(ins):return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in ins)
def branch(pc,target,predicate):
    delta=target-pc-16;assert 0<=delta<1024
    return 0x100007547|((delta&1023)<<14)|((delta>>10)<<34)|(predicate<<24)
examples=0
for x in parse((p/'ldred32.sass').read_text()):
    m=re.match(r'BRA.U (!?)UP(\d), 0x([0-9a-f]+)',x['asm'])
    if m and 0<=int(m[3],16)-x['pc']-16<1024:
        assert x['lo']==branch(x['pc'],int(m[3],16),int(m[2])+(8 if m[1] else 0))
        assert x['hi']&0xffffffff==0x0b800000;examples+=1
assert examples>=10
variants={};functions=[]
for tag in ('fallthrough','taken_next','taken_skip','taken_dynamic'):
    binary=raw
    for part in sass.split('Function : ')[1:]:
        name=part.splitlines()[0].strip();n=int(re.search(r'ILi(\d+)EE',name)[1]);ins=parse(part)
        indices=[i for i,x in enumerate(ins) if x['asm']=='IMAD R11, R11, R4, R5']
        assert len(indices)==2*n and all(ins[i]['pc']==i*16 for i in range(len(ins)))
        # Compiler interleaves the first two IMADs with loop control. Replace
        # those with equal NOP controls in all arms; use the contiguous tail.
        body=indices[2:];assert body==list(range(body[0],body[0]+2*n-2))
        meta=re.search(r'\n\.nv\.info\.'+re.escape(name)+r'\n(.*?)(?=\n\.[^\n]|\Z)',elf,re.S);assert meta
        protected=[]
        for attr in meta[1].split('Attribute:')[1:]:
            if 'INSTR_OFFSETS' in attr.splitlines()[0]:
                protected.extend(int(v,16) for v in re.findall(r'0x([0-9a-f]+)',attr.split('Value:',1)[1].split('\n\t<',1)[0]))
        assert not set(protected).intersection(ins[i]['pc'] for i in indices)
        reloc=[l for l in elf.splitlines() if l.split() and l.split()[-1]=='.rela.text.'+name]
        assert not reloc or (len(reloc)==1 and reloc[0].split()[2]=='0')
        for x in ins:
            if 'BRA' in x['asm'] or 'BSSY' in x['asm']:
                targets=[int(v,16) for v in re.findall(r'0x([0-9a-f]+)',x['asm'])]
                assert not set(targets).intersection(ins[i]['pc'] for i in body)
        code=[dict(x) for x in ins]
        for i in indices[:2]:
            code[i]['lo']=0x7918;code[i]['hi']&=0xffffffff00000000
        for a,b in zip(body[::2],body[1::2]):
            target=ins[a]['pc']+(16 if tag=='taken_next' else 32)
            code[a]['lo']=branch(ins[a]['pc'],target,15 if tag=='fallthrough' else (0 if tag=='taken_dynamic' else 7))
            code[a]['hi']=0x000fea000b800000 # stall 5, yield 1, no scoreboards
            code[b]['lo']=0x7918;code[b]['hi']=0x000fe20000000000 # NOP stall 1
        needle=encode(ins);assert binary.count(needle)==1
        binary=binary.replace(needle,encode(code))
        if tag=='fallthrough':functions.append(dict(name=name,nominal_pairs=n,branch_pairs=n-1,
            body_start=hex(ins[body[0]]['pc']),body_end_exclusive=hex(ins[body[-1]]['pc']+16),
            protected_offsets=[hex(x) for x in protected],loop_control_unchanged=True))
    f=p/f'uniform_branch_{tag}.cubin';f.write_bytes(binary)
    dis=subprocess.check_output([dump,'--dump-sass',str(f)],text=True)
    (p/f'uniform_branch_{tag}.sass').write_text(dis)
    for part in dis.split('Function : ')[1:]:
        name=part.splitlines()[0].strip();info=next(x for x in functions if x['name']==name)
        region=[x for x in parse(part) if int(info['body_start'],16)<=x['pc']<int(info['body_end_exclusive'],16)]
        for a,b in zip(region[::2],region[1::2]):
            target=a['pc']+(16 if tag=='taken_next' else 32)
            assert a['asm']==f'BRA.U {"!UPT" if tag=="fallthrough" else ("UP0" if tag=="taken_dynamic" else "UPT")}, {hex(target)}'
            assert b['asm']=='NOP'
    variants[tag]=dict(sha256=hashlib.sha256(binary).hexdigest(),body_branch_stall=5,body_nop_stall=1)
result=dict(status='static audit PASS; runtime/loaded validation required',variants=variants,functions=functions,
    encoding_examples=examples,raw_sha256=hashlib.sha256(raw).hexdigest(),
    intended_output='All IMAD scaffold instructions replaced; output remains threadIdx.x+1',
    limitations=['UPT/!UPT and ready runtime UP0; dynamic arm falls through on final loop','Forward branch targets one/two instructions ahead','No backwards branch claim'])
(p/'uniform_branch_patch_audit.json').write_text(json.dumps(result,indent=2))
print('UNIFORM_BRANCH_STATIC_AUDIT_PASS',examples)
