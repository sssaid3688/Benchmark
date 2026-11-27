"""Replicate native FA's explicit store read tag before the fence experiment.

The full per-element check kept source registers live and ptxas omitted the
store read tag. Reserve a free read tag identically in both arms, including a pre-start
wait and a post-clock first-load wait; only end-clock wait-on-fence differs.
"""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
raw=(p/'tmem_store_boundary_early').read_bytes()
sass=(p/'tmem_store_boundary_early.sass').read_text()
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def encode(xs):return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
early=raw;wait=raw;changes=[]
for part in sass.split('Function : ')[1:]:
    name=part.splitlines()[0].strip()
    ins=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,part)]
    clocks=[i for i,x in enumerate(ins) if 'SR_CLOCKLO' in x['asm']]
    assert len(clocks)==2
    a,b=clocks;c=a+1;f=c+1
    assert ins[c]['asm'].startswith('STTM') and ins[f]['asm']=='FENCE.VIEW.ASYNC.T' and b==f+1
    assert (ins[c]['hi']>>49)&7==7 and (ins[f]['hi']>>46)&7==0
    assert (ins[a]['hi']>>52)&63==0 and (ins[b]['hi']>>52)&63==0
    ld=next(i for i in range(b+1,len(ins)) if ins[i]['asm'].startswith('LDTM'))
    # No newly introduced pending tag is reused before its explicit wait.
    occupied={(x['hi']>>shift)&7 for x in ins[c+1:ld] for shift in (46,49)}
    tag=next(t for t in range(1,6) if t not in occupied)
    needle=encode(ins);assert raw.count(needle)==1
    code=[dict(x) for x in ins]
    code[a]['hi']|=1<<(52+tag) # resolve old tag before start timestamp
    code[c]['hi']=(code[c]['hi']&~(7<<49))|(tag<<49)
    code[ld]['hi']|=1<<(52+tag) # preserve lifetime through first readback
    early=early.replace(needle,encode(code));code[b]['hi']|=1<<52
    wait=wait.replace(needle,encode(code))
    changes.append(dict(function=name,start_pc=hex(ins[a]['pc']),store_pc=hex(ins[c]['pc']),
                        fence_pc=hex(ins[f]['pc']),end_pc=hex(ins[b]['pc']),
                        first_load_pc=hex(ins[ld]['pc']),store_read_tag=tag,fence_tag=0))
assert len(changes)==3
diff=[i for i,(x,y) in enumerate(zip(early,wait)) if x!=y]
assert len(diff)==3 and all((early[i]^wait[i]).bit_count()==1 for i in diff)
for tag,binary in [('early',early),('wait',wait)]:
    f=p/f'tmem_store_tracked_{tag}';f.write_bytes(binary);f.chmod(0o755)
    (p/f'tmem_store_tracked_{tag}.sass').write_text(subprocess.check_output([dump,'--dump-sass',str(f)],text=True))
out=dict(status='static PASS; runtime required',changes=changes,
         parent_sha256=hashlib.sha256(raw).hexdigest(),early_sha256=hashlib.sha256(early).hexdigest(),
         wait_sha256=hashlib.sha256(wait).hexdigest(),early_wait_differing_bits=3,
         limits='Common native-style store read tag is deliberately added in both arms. No instruction or data operand changes; pre-start tag wait excludes previous pending use from timing. Not a universal fence-latency claim.')
(p/'tmem_store_tracked_patch_audit.json').write_text(json.dumps(out,indent=2))
print('TMEM_STORE_TRACKED_STATIC_PASS')
