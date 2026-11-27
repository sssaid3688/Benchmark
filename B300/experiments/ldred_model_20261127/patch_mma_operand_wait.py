"""Only add last-MMA operand-read scoreboard wait to the second timestamp."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
r=Path(__file__).resolve().parent
src=r/'mma_operand_boundary';dst=r/'mma_operand_wait'
sass=(r/'mma_operand_boundary.sass').read_text()
original=src.read_bytes();patched=bytearray(original);changes=[]
p=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
for part in sass.split('Function : ')[1:]:
 name=part.splitlines()[0].strip()
 ins=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(p,part)]
 clocks=[i for i in ins if 'SR_CLOCKLO' in i['asm']];assert len(clocks)==5
 first,end=clocks[2],clocks[3]
 mma=[i for i in ins if i['asm'].startswith('UTCQMMA')]
 assert first['pc']+16==mma[0]['pc'] and mma[-1]['pc']<end['pc']
 assert all(not (i['asm'].startswith('UTCBAR') or 'SYNCS.PHASECHK' in i['asm']) for i in ins if first['pc']<i['pc']<end['pc'])
 last=mma[-1];tag=(last['hi']>>49)&7;assert tag<6
 assert ((end['hi']>>52)&63)==0
 assert all(not ((i['hi']>>46)&7)==tag and not ((i['hi']>>49)&7)==tag for i in ins if last['pc']<i['pc']<end['pc'])
 # Match the complete native text so identical timestamp triples in different kernels are unambiguous.
 assert all(i["pc"]==j*16 for j,i in enumerate(ins))
 needle=b''.join(struct.pack('<QQ',i['lo'],i['hi']) for i in ins)
 assert original.count(needle)==1
 offset=original.index(needle)+end["pc"]
 before=struct.pack('<QQ',end['lo'],end['hi']);after=struct.pack('<QQ',end['lo'],end['hi']|(1<<(52+tag)))
 assert patched[offset:offset+16]==before
 patched[offset:offset+16]=after
 changes.append(dict(function=name,first_mma_pc=hex(mma[0]['pc']),last_mma_pc=hex(last['pc']),clock_pc=hex(end['pc']),read_tag=tag,wait_mask_before=0,wait_mask_after=1<<tag,file_offset=offset,first_clock_to_mma_encoded=(first['hi']>>41)&15))
assert len(changes)==8
changed=[i for i,(a,b) in enumerate(zip(original,patched)) if a!=b]
assert len(changed)==8 and set(changed)=={c['file_offset']+14 for c in changes}
# Each edit changes a single bit in the scoreboard-wait field, no other file bytes.
assert all((original[i]^patched[i]) & ((original[i]^patched[i])-1)==0 for i in changed)
dst.write_bytes(patched);dst.chmod(src.stat().st_mode)
(r/'mma_operand_wait.sass').write_text(subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-sass',str(dst)],text=True))
result=dict(early_sha256=hashlib.sha256(original).hexdigest(),wait_sha256=hashlib.sha256(patched).hexdigest(),changed_bytes=8,changes=changes,interpretation='Read-scoreboard release of the last MMA in the group. Not accumulator completion; early control and full-output validation are required.',limits=['Earlier untagged MMAs are not assigned new scoreboard controls','A tag can aggregate multiple prior MMA reads as in native code','No claim of a universal issue-relative read latency before command-count comparison','Actual loaded native boundary must still be checked'])
(r/'mma_operand_wait_patch_audit.json').write_text(json.dumps(result,indent=2))
print('OPERAND_WAIT_PATCH_AUDITED',8)
