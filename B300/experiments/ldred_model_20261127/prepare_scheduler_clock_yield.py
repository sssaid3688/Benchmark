"""Stall4 clock yield holdout: next-cycle exclusion is mathematically redundant."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest();dump='/usr/local/cuda-13.0/bin/cuobjdump'
old=json.loads((p/'scheduler_clock_trace_static_audit.json').read_text())
v=next(v for v in old['variants'] if v['mode']=='cs4_tail1');f=p/v['filename'];raw=f.read_bytes();assert sha(raw)==v['sha256']
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def parse(s):return [dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
def enc(xs):return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
xs=parse(f.with_suffix('.sass').read_text());ys=[dict(x) for x in xs];changes=[]
for x,y in zip(xs,ys):
    if 'SR_CLOCKLO' not in x['asm']:continue
    assert (x['hi']>>41)&15==4 and (x['hi']>>45)&1==1 and (x['hi']>>58)&15==0
    y['hi']^=1<<45;changes.append(hex(x['pc']))
assert len(changes)==32 and raw.count(enc(xs))==1
data=raw.replace(enc(xs),enc(ys));assert sum(a!=b for a,b in zip(raw,data))==32
dst=p/'scheduler_clock_trace_cs4_clock0_tail1.cubin';assert not dst.exists();dst.write_bytes(data)
sass=subprocess.check_output([dump,'--dump-sass',str(dst)],text=True);dst.with_suffix('.sass').write_text(sass);assert parse(sass)==ys
assert subprocess.check_output([dump,'--dump-resource-usage',str(dst)],text=True)==subprocess.check_output([dump,'--dump-resource-usage',str(f)],text=True)
assert '.entry' not in subprocess.check_output([dump,'--dump-ptx',str(dst)],text=True)
out=dict(status='STATIC PASS; prospective runtime comparison not yet collected',
         baseline=v,variant=dict(mode='cs4_clock0_tail1',filename=dst.name,sha256=sha(data)),
         only32_bit109_changes=changes,all_target_stalls=4,no_reuse_or_special_mark_fields=True,
         common_trace_instructions='32 CS2R clock reads plus 288 NOP; no general-purpose source-register read or arithmetic in trace',
         prospective_predictions=[
           'Next-cycle-only exclusion predicts no change: the original four-cycle delay already excludes the next three cycles.',
           'Single-warp primary spacing remains 13 cycles, apart from unmodeled front-end bubbles.',
           'If multiwarp progress changes, a model with only next-cycle exclusion and fixed resources is rejected even without arithmetic source reuse.',
           'A changed trace can establish a persistent scheduling/allocation effect, but not alone identify youngest/oldest/rotating priority or physical circuitry.'],
         order=['baseline','variant','variant','baseline'],full_FA_time_used=False)
(p/'scheduler_clock_yield_static_audit.json').write_text(json.dumps(out,indent=2)+'\n')
print('CLOCK_STALL4_YIELD_CONTROL_STATIC_PASS',flush=True)
