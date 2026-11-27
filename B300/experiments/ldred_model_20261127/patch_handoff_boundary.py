"""Move producer timestamp to the immediate pre-arrive boundary; no code rebuild."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
from run_ablation import OUT,BIN
src=BIN/'b300_fa_barrier_handoff';dst=OUT/'barrier_handoff_boundary'
old_audit=json.loads((OUT/'barrier_handoff_audit.json').read_text())
raw=src.read_bytes();assert hashlib.sha256(raw).hexdigest()==old_audit['sha256']
dump='/usr/local/cuda-13.0/bin/cuobjdump'
sass=subprocess.check_output([dump,'--dump-sass',str(src)],text=True)
elf=subprocess.check_output([dump,'--dump-elf',str(src)],text=True)
parts=sass.split('Function : ')[1:];assert len(parts)==1
name=parts[0].splitlines()[0].strip()
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
ins=[dict(pc=int(m[1],16),asm=m[2].strip(),raw=struct.pack('<QQ',int(m[3],16),int(m[4],16))) for m in re.finditer(pat,parts[0])]
clocks=[i for i,x in enumerate(ins) if 'SR_CLOCKLO' in x['asm']];assert len(clocks)==5
end=next(i for i,x in enumerate(ins) if x['asm'].startswith('SYNCS.ARRIVE'))
start=max(i for i in clocks if i<end)
region=ins[start:end];lo,hi=ins[start]['pc'],ins[end]['pc']
reg=int(re.search(r'CS2R R(\d+)',region[0]['asm'])[1])
for x in region[1:]:
    assert not re.search(r'(?<![A-Z0-9_])R(?:'+str(reg)+'|'+str(reg+1)+r')(?!\d)',x['asm']),x
    assert not re.search(r'\b(BRA|BSSY|BSYNC|CALL|RET|EXIT|SYNCS)\b',x['asm']),x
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
assert len(reloc)==1 and reloc[0].split()[2]=='0',reloc
needle=b''.join(x['raw'] for x in region);assert raw.count(needle)==1
at=raw.index(needle);replacement=needle[16:]+needle[:16]
new=raw[:at]+replacement+raw[at+len(needle):];assert len(new)==len(raw)
dst.write_bytes(new);dst.chmod(src.stat().st_mode)
dis=subprocess.check_output([dump,'--dump-sass',str(dst)],text=True)
(OUT/'barrier_handoff_boundary.sass').write_text(dis)
actual=[struct.pack('<QQ',int(m[3],16),int(m[4],16)) for m in re.finditer(pat,dis)]
expected=[x['raw'] for x in ins[:start]+region[1:]+region[:1]+ins[end:]];assert actual==expected
audit=dict(original_sha256=hashlib.sha256(raw).hexdigest(),patched_sha256=hashlib.sha256(new).hexdigest(),
           function=name,old_clock_pc=hex(lo),new_clock_pc=hex(hi-16),arrive_pc=hex(hi),
           byte_offset=at,bytes=len(needle),all_other_bytes_unchanged=True,
           protected_runtime_offsets=[hex(x) for x in offsets],
           region_before=[dict(pc=hex(x['pc']),asm=x['asm']) for x in region],
           limits=['Same-SM local handoff only; 1/4/8 consumers',
                   'Embedded IR unchanged; loaded native SASS verification required',
                   'No production FA changed; consumer clock exit still included'])
(OUT/'handoff_boundary_patch_audit.json').write_text(json.dumps(audit,indent=2))
print('HANDOFF_BOUNDARY_PATCH_AUDITED',flush=True)
