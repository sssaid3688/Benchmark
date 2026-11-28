"""No-source/no-destination NOP stall4 yield control; clock instructions identical."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest();dump='/usr/local/cuda-13.0/bin/cuobjdump'
a=json.loads((p/'scheduler_clock_trace_static_audit.json').read_text());v=next(x for x in a['variants'] if x['mode']=='cs1_tail1')
src=p/v['filename'];raw=src.read_bytes();assert sha(raw)==v['sha256']
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def parse(s):return [dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
def enc(xs):return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
xs=parse(src.with_suffix('.sass').read_text());assert raw.count(enc(xs))==1
records=[];previous=None;first=a['trace_region'][0]
for y in [1,0]:
    ys=[dict(x) for x in xs];pcs=[]
    for i in range(32):
        x=ys[(first+i*160+48)//16];assert x['asm']=='NOP' and x['hi']==0x000fe20000000000
        x['hi']=(x['hi']&~((15<<41)|(1<<45)))|(4<<41)|(y<<45);pcs.append(hex(x['pc']))
    data=raw.replace(enc(xs),enc(ys));mode=f'cs1_nop4_y{y}';dst=p/f'scheduler_clock_trace_{mode}.cubin'
    assert not dst.exists();dst.write_bytes(data)
    sass=subprocess.check_output([dump,'--dump-sass',str(dst)],text=True);dst.with_suffix('.sass').write_text(sass);assert parse(sass)==ys
    assert subprocess.check_output([dump,'--dump-resource-usage',str(dst)],text=True)==subprocess.check_output([dump,'--dump-resource-usage',str(src)],text=True)
    assert '.entry' not in subprocess.check_output([dump,'--dump-ptx',str(dst)],text=True)
    if previous:
        other,xx=previous;assert sum(a!=b for a,b in zip(other,data))==32
        diffs=[(a,b) for a,b in zip(xx,ys) if a!=b];assert len(diffs)==32
        assert all(a['asm']==b['asm']=='NOP' and a['lo']==b['lo'] and a['hi']^b['hi']==1<<45 for a,b in diffs)
    previous=(data,ys);records.append(dict(mode=mode,filename=dst.name,sha256=sha(data)))
out=dict(status='STATIC PASS; runtime pending',baseline=records[0],variant=records[1],
         target_Nop_pcs=pcs,all_target_stalls=4,only32_bit109_pair_changes=True,
         all_clock_instructions_and_other_fields_identical=True,order=['baseline','variant','variant','baseline'],
         prospective_predictions=[
           'Next-cycle-only exclusion predicts identical behavior; existing NOP delay4 dominates it.',
           'Single-warp basic clock spacing should be13 in both arms.',
           'A multiwarp difference transfers the effect from CS2R to a no-source/no-destination NOP, rejecting clock-specific RF read/write behavior as its sole explanation.',
           'If no difference, retain the clock-specific possibility; do not generalize the earlier clock result.'],
         full_FA_time_used=False)
(p/'scheduler_nop_yield_static_audit.json').write_text(json.dumps(out,indent=2)+'\n')
s=(p/'run_scheduler_clock_yield.py').read_text().replace('scheduler_clock_yield','scheduler_nop_yield').replace('CLOCK_YIELD','NOP_YIELD')
f=p/'run_scheduler_nop_yield.py';assert not f.exists();compile(s,str(f),'exec');f.write_text(s)
print('NOP_STALL4_YIELD_EXACT32BIT_CONTROL_PASS',flush=True)
