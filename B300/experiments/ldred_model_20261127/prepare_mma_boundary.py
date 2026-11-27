"""Move only a measurement timestamp, preserving all computational instructions.

Experimental copy of the independent microbenchmark; NEVER patch native FA.
All text relocations must be empty and no runtime metadata offset may move.
Runtime output checks and loaded-kernel SASS audit remain required.
"""
from pathlib import Path
import hashlib,json,re,struct,subprocess
ROOT=Path(__file__).resolve().parent
src=ROOT/'mma_ready_handoff';dst=ROOT/'mma_ready_handoff_boundary'
dump='/usr/local/cuda-13.0/bin/cuobjdump'
sass=subprocess.check_output([dump,'--dump-sass',str(src)],text=True)
elf=subprocess.check_output([dump,'--dump-elf',str(src)],text=True)
original=src.read_bytes();patched=bytearray(original)
pattern=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def parse(s):
    functions={}
    for part in s.split('Function : ')[1:]:
        name=part.splitlines()[0].strip()
        functions[name]=[dict(pc=int(m[1],16),asm=m[2].strip(),raw=struct.pack('<QQ',int(m[3],16),int(m[4],16))) for m in re.finditer(pattern,part)]
    return functions
before=parse(sass);changes=[];expected={}
assert len(before)==8,len(before)
for name,ins in before.items():
    clocks=[k for k,i in enumerate(ins) if 'SR_CLOCKLO' in i['asm']]
    assert len(clocks)==5
    start=clocks[2];end=next(k for k,i in enumerate(ins) if i['asm'].startswith('UTCQMMA'))
    lo,hi=ins[start]['pc'],ins[end]['pc']
    region=ins[start:end];assert all(i['pc']==lo+16*j for j,i in enumerate(region))
    clock=region[0];reg=int(re.search(r'CS2R R(\d+)',clock['asm'])[1])
    for i in region[1:]:
        assert not re.search(r'(?<![A-Z0-9_])R(?:'+str(reg)+'|'+str(reg+1)+r')(?!\d)',i['asm']),i
        assert not re.search(r'\b(BRA|BSSY|BSYNC|CALL|RET|EXIT|SYNCS|UTCBAR|UTCQMMA)\b',i['asm']),i
    for i in ins:
        if re.search(r'\b(BRA|BSSY|CALL)\b',i['asm']):
            targets=[int(x,16) for x in re.findall(r'0x([0-9a-f]+)',i['asm'])]
            assert not any(lo<t<hi for t in targets),(name,i)
    metadata=re.search(r'\n\.nv\.info\.'+re.escape(name)+r'\n(.*?)(?=\n\.[^\n]|\Z)',elf,re.S)
    assert metadata,name
    offsets=[]
    for attr in metadata[1].split('Attribute:')[1:]:
        attr_name=attr.splitlines()[0].strip()
        if 'INSTR_OFFSETS' in attr_name:
            value=attr.split('Value:',1)[1].split('\n\t<',1)[0]
            if 'MBARRIER' in attr_name:
                values=[int(x,16) for x in re.findall(r'^\s*0x([0-9a-f]+)\s*:',value,re.M)]
            else:values=[int(x,16) for x in re.findall(r'0x([0-9a-f]+)',value)]
            offsets.extend(values)
    assert offsets and not any(lo<=x<hi for x in offsets),(name,offsets,lo,hi)
    # cuobjdump section listing: size=0 for each .rela.text kernel section.
    relocation=[line for line in elf.splitlines() if line.split() and line.split()[-1]=='.rela.text.'+name]
    assert len(relocation)==1 and relocation[0].split()[2]=='0',relocation
    needle=b''.join(i['raw'] for i in region);assert original.count(needle)==1,name
    pos=original.index(needle);replacement=needle[16:]+needle[:16]
    patched[pos:pos+len(needle)]=replacement
    expected[name]=[i['raw'] for i in ins[:start]]+[i['raw'] for i in region[1:]]+[clock['raw']]+[i['raw'] for i in ins[end:]]
    changes.append(dict(function=name,old_clock_pc=hex(lo),new_clock_pc=hex(hi-16),
        first_mma_pc=hex(hi),file_offset=pos,bytes=len(needle),
        region_before=[dict(pc=hex(i['pc']),asm=i['asm']) for i in region],
        protected_metadata_offsets=[hex(x) for x in offsets]))
assert len(patched)==len(original)
dst.write_bytes(patched);dst.chmod(src.stat().st_mode)
after_sass=subprocess.check_output([dump,'--dump-sass',str(dst)],text=True)
(ROOT/'mma_ready_handoff_boundary.sass').write_text(after_sass)
after=parse(after_sass);assert before.keys()==after.keys()
for name,ins in after.items():assert [i['raw'] for i in ins]==expected[name],name
reconstructed=bytearray(patched)
for c in changes:
    a=c['file_offset'];b=a+c['bytes'];new=bytes(reconstructed[a:b]);reconstructed[a:b]=new[-16:]+new[:-16]
assert bytes(reconstructed)==original,'Unexpected bytes changed outside clock rotation'
audit=dict(original_sha256=hashlib.sha256(original).hexdigest(),patched_sha256=hashlib.sha256(patched).hexdigest(),
    operation='Rotate one original CS2R clock behind straight-line setup, immediately before first MMA',
    changed_functions=changes,computational_instruction_order_preserved=True,
    all_other_file_bytes_unchanged=True,text_relocations_empty=True,runtime_metadata_offsets_unmoved=True,
    limitations=['Debug line mappings for moved setup instructions are stale; use raw PC/SASS only',
        'Independent calibration binary only, production FA untouched',
        'Actual loaded SASS and output checks still required before interpreting numbers',
        'Embedded Mercury IR is not changed; must confirm driver executes patched native SASS',
        'Result still includes MMA initiation/service, completion, commit and consumer exit'])
(ROOT/'mma_boundary_patch_audit.json').write_text(json.dumps(audit,indent=2))
print('MMA_BOUNDARY_PATCH_AUDITED',len(changes),flush=True)
