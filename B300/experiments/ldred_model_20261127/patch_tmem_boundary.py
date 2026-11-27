"""Create two audited copies: clock boundary only, then end-clock load wait.

The compiler places tcgen05.wait::ld obligations at later users, leaving the
independent stop-clock free to issue early. Therefore the unpatched timing is
NOT load completion. Only the experimental cubin copies are patched.
"""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
src=p/'tmem_boundary_probe.cubin';raw=src.read_bytes()
sass=subprocess.check_output([dump,'--dump-sass',str(src)],text=True)
elf=subprocess.check_output([dump,'--dump-elf',str(src)],text=True)
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
copies={False:bytearray(raw),True:bytearray(raw)};checks=[];expected={False:{},True:{}}
for part in sass.split('Function : ')[1:]:
    name=part.splitlines()[0].strip();mode=int(re.search(r'ILi(\d)EE',name)[1])
    ins=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,part)]
    assert all(x['pc']==16*j for j,x in enumerate(ins))
    clocks=[j for j,x in enumerate(ins) if 'SR_CLOCKLO' in x['asm']];assert len(clocks)==2
    loads=[j for j,x in enumerate(ins) if x['asm'].startswith('LDTM')]
    assert len(loads)==(2 if mode>=4 else 1) and clocks[0]<loads[0]<=loads[-1]<clocks[1]
    a,b=clocks[0],loads[0];clock=ins[a];lo,hi=clock['pc'],ins[b]['pc']
    reg=int(re.search(r'CS2R R(\d+)',clock['asm'])[1])
    for x in ins[a+1:b]:
        assert not re.search(r'(?<![A-Z0-9_])R(?:'+str(reg)+'|'+str(reg+1)+r')(?!\d)',x['asm'])
        assert x['asm'].split()[0] in ('WARPSYNC.ALL','R2UR'),x
    for x in ins:
        if re.search(r'\b(BRA|BSSY|CALL)\b',x['asm']):
            assert not any(lo<int(t,16)<hi for t in re.findall(r'0x([0-9a-f]+)',x['asm']))
    metadata=re.search(r'\n\.nv\.info\.'+re.escape(name)+r'\n(.*?)(?=\n\.[^\n]|\Z)',elf,re.S);assert metadata
    offsets=[]
    for attr in metadata[1].split('Attribute:')[1:]:
        if 'INSTR_OFFSETS' in attr.splitlines()[0]:
            value=attr.split('Value:',1)[1].split('\n\t<',1)[0]
            offsets.extend(int(t,16) for t in re.findall(r'0x([0-9a-f]+)',value))
    assert not any(lo<=x<hi for x in offsets),(name,offsets)
    reloc=[line for line in elf.splitlines() if line.split() and line.split()[-1]=='.rela.text.'+name]
    assert len(reloc)==1 and reloc[0].split()[2]=='0',reloc
    def encode(seq):return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in seq)
    needle=encode(ins);assert raw.count(needle)==1,name
    pos=raw.index(needle)
    rotated=ins[:a]+ins[a+1:b]+[clock]+ins[b:]
    mask=0
    for j in loads:
        bit=(ins[j]['hi']>>46)&7;assert bit<6;mask|=1<<bit
    stop=rotated[clocks[1]]
    assert (stop['hi']>>52)&63==0 and (stop['hi']>>46)&7==7
    for wait in (False,True):
        changed=[dict(x) for x in rotated]
        if wait:changed[clocks[1]]['hi']|=mask<<52
        replacement=encode(changed);copies[wait][pos:pos+len(needle)]=replacement
        expected[wait][name]=replacement
    checks.append(dict(mode=mode,function=name,old_start_pc=hex(lo),new_start_pc=hex(hi-16),
                       first_load_pc=hex(hi),end_clock_pc=hex(stop['pc']),end_clock_wait_mask=mask,
                       loads=[dict(pc=hex(ins[j]['pc']),asm=ins[j]['asm'],write_barrier=(ins[j]['hi']>>46)&7) for j in loads],
                       protected_metadata_offsets=[hex(x) for x in offsets],file_offset=pos,bytes=len(needle)))
assert len(checks)==6
diff=[i for i,(a,b) in enumerate(zip(copies[False],copies[True])) if a!=b]
# Each wait mask lies in one byte of a stop-clock instruction.
assert len(diff)==6,diff
for wait,content in copies.items():
    tag='wait' if wait else 'early';dest=p/f'tmem_boundary_{tag}.cubin';dest.write_bytes(content)
    dis=subprocess.check_output([dump,'--dump-sass',str(dest)],text=True)
    (p/f'tmem_boundary_{tag}.sass').write_text(dis)
    for part in dis.split('Function : ')[1:]:
        name=part.splitlines()[0].strip()
        code=b''.join(struct.pack('<QQ',int(m[3],16),int(m[4],16)) for m in re.finditer(pat,part))
        assert code==expected[wait][name],name
audit=dict(original_cubin_sha256=hashlib.sha256(raw).hexdigest(),
           early_cubin_sha256=hashlib.sha256(copies[False]).hexdigest(),wait_cubin_sha256=hashlib.sha256(copies[True]).hexdigest(),
           host_sha256=hashlib.sha256((p/'tmem_boundary_driver').read_bytes()).hexdigest(),
           pair_differing_byte_offsets=diff,changed_functions=checks,
           intervention='Both copies rotate start clock behind address/WARPSYNC setup. Pair differs ONLY by six end-clock wait-mask bytes.',
           warning='Unmodified compiler stop clock has no load-result wait. Early arm measures issue path, not completion.',
           limits=['Native runtime metadata and text relocations checked; debug lines may be stale',
                   'Embedded Mercury IR unchanged: loaded SASS must confirm rotated clock locations',
                   'Only independent microbenchmark copies; production FA untouched',
                   'Timing reflects scoreboard completion plus explicit clock boundary; not a resource throughput measurement'])
(p/'tmem_boundary_patch_audit.json').write_text(json.dumps(audit,indent=2))
print('TMEM_BOUNDARY_PAIR_AUDITED',flush=True)
