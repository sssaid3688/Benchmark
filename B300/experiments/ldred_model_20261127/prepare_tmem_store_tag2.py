"""Test native-style fence tag 2, with full checks outside timing unchanged."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
raw=(p/'tmem_store_boundary_early').read_bytes();sass=(p/'tmem_store_boundary_early.sass').read_text()
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def encode(xs):return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
early=raw;wait=raw;changes=[]
for part in sass.split('Function : ')[1:]:
    name=part.splitlines()[0].strip()
    ins=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,part)]
    a,b=[i for i,x in enumerate(ins) if 'SR_CLOCKLO' in x['asm']];c=a+1;f=c+1
    assert ins[c]['asm'].startswith('STTM') and ins[f]['asm']=='FENCE.VIEW.ASYNC.T' and b==f+1
    assert (ins[c]['hi']>>49)&7==7 and (ins[f]['hi']>>46)&7==0
    ld=next(i for i in range(b+1,len(ins)) if ins[i]['asm'].startswith('LDTM'))
    occupied={(x['hi']>>shift)&7 for x in ins[f+1:ld] for shift in (46,49)}
    assert 2 not in occupied
    read_tag=next(t for t in (1,3,4,5) if t not in occupied)
    assert all(not ((x['hi']>>52)&1) for x in ins[f+1:ld])
    assert (ins[ld]['hi']>>52)&1
    needle=encode(ins);assert raw.count(needle)==1
    code=[dict(x) for x in ins]
    code[a]['hi']|=(1|4|(1<<read_tag))<<52
    code[c]['hi']=(code[c]['hi']&~(7<<49))|(read_tag<<49)
    code[f]['hi']=(code[f]['hi']&~(7<<46))|(2<<46)
    code[ld]['hi']=(code[ld]['hi']&~(1<<52))|((4|(1<<read_tag))<<52)
    early=early.replace(needle,encode(code));code[b]['hi']|=1<<54
    wait=wait.replace(needle,encode(code))
    changes.append(dict(function=name,start_pc=hex(ins[a]['pc']),store_pc=hex(ins[c]['pc']),
                        fence_pc=hex(ins[f]['pc']),end_pc=hex(ins[b]['pc']),first_load_pc=hex(ins[ld]['pc']),
                        store_read_tag=read_tag,fence_tag=2))
assert len(changes)==3
diff=[i for i,(x,y) in enumerate(zip(early,wait)) if x!=y]
assert len(diff)==3 and all((early[i]^wait[i]).bit_count()==1 for i in diff)
for tag,binary in [('early',early),('wait',wait)]:
    f=p/f'tmem_store_tag2_{tag}';f.write_bytes(binary);f.chmod(0o755)
    (p/f'tmem_store_tag2_{tag}.sass').write_text(subprocess.check_output([dump,'--dump-sass',str(f)],text=True))
out=dict(status='static PASS; runtime required',changes=changes,parent_sha256=hashlib.sha256(raw).hexdigest(),
         early_sha256=hashlib.sha256(early).hexdigest(),wait_sha256=hashlib.sha256(wait).hexdigest(),
         early_wait_differing_bits=3,note='Fence tag remapped from 0 to native-style 2 in both arms; first readback wait retargeted and all introduced tags resolved before the start timestamp. Only end-clock wait differs between arms.')
(p/'tmem_store_tag2_patch_audit.json').write_text(json.dumps(out,indent=2))
print('TMEM_STORE_TAG2_STATIC_PASS')
