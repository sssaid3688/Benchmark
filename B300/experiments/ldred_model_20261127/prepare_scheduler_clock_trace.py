"""Prepare four exact controls with no arithmetic operand reads in the trace body."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest();dump='/usr/local/cuda-13.0/bin/cuobjdump'
a=json.loads((p/'scheduler_clock_trace_scaffold_audit.json').read_text())
src=p/'scheduler_clock_trace_scaffold.cubin';raw=src.read_bytes();assert sha(raw)==a['cubin_sha256']
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def parse(s):return [dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
def enc(xs):return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
xs=parse((p/'scheduler_clock_trace_scaffold.sass').read_text());assert raw.count(enc(xs))==1
base=[dict(x) for x in xs];first,last=a['timed_region']
for x in base:
    if first<=x['pc']<=last:
        if 'SR_CLOCKLO' in x['asm']:
            assert ((x['hi']>>46)&7)==7 and ((x['hi']>>49)&7)==7 and ((x['hi']>>52)&63)==0
            x['hi']=(x['hi']&~((15<<41)|(1<<45)))|(1<<41)|(1<<45)
        else:
            assert x['asm'].startswith(('NANOSLEEP','NOP'))
            x.update(asm='NOP',lo=0x7918,hi=0x000fe20000000000)
records=[];variants={}
for stall in [1,4]:
    for y in [1,0]:
        ys=[dict(x) for x in base]
        for i in range(32):
            clock=ys[(first+i*160)//16];assert 'SR_CLOCKLO' in clock['asm']
            clock['hi']=(clock['hi']&~(15<<41))|(stall<<41)
            tail=ys[(first+i*160+144)//16];assert tail['asm']=='NOP'
            tail['hi']=(tail['hi']&~(1<<45))|(y<<45)
        mode=f'cs{stall}_tail{y}';out=raw.replace(enc(xs),enc(ys));variants[mode]=ys
        dst=p/f'scheduler_clock_trace_{mode}.cubin';assert not dst.exists();dst.write_bytes(out)
        sass=subprocess.check_output([dump,'--dump-sass',str(dst)],text=True);dst.with_suffix('.sass').write_text(sass)
        assert parse(sass)==ys
        assert subprocess.check_output([dump,'--dump-resource-usage',str(dst)],text=True)==a['resources']
        assert '.entry' not in subprocess.check_output([dump,'--dump-ptx',str(dst)],text=True)
        records.append(dict(mode=mode,clock_stall=stall,tail_raw_yield=y,filename=dst.name,sha256=sha(out)))
for stall in [1,4]:
    aa=variants[f'cs{stall}_tail1'];bb=variants[f'cs{stall}_tail0']
    changed=[(x,y) for x,y in zip(aa,bb) if x!=y];assert len(changed)==32
    assert all(x['asm']==y['asm']=='NOP' and x['lo']==y['lo'] and x['hi']^y['hi']==1<<45 for x,y in changed)
for y in [1,0]:
    aa=variants[f'cs1_tail{y}'];bb=variants[f'cs4_tail{y}']
    changed=[(x,y) for x,y in zip(aa,bb) if x!=y];assert len(changed)==32
    assert all('SR_CLOCKLO' in x['asm'] and x['asm']==y['asm'] and x['lo']==y['lo'] and x['hi']^y['hi']==5<<41 for x,y in changed)
result=dict(status='STATIC PASS; runtime pending',variants=records,clocks=32,NOPs=288,
            instructions_per_clock_group=10,trace_region=[first,last],registers=78,local_spill_bytes=0,
            no_GPU_run_of_NANOSLEEP_scaffold=True,all_stores_after_trace=True,
            source_reference='https://arxiv.org/html/2503.20481v1#S5.SS1',
            prospective_predictions={
              'single_warp':'For issue-only clocks, consecutive snapshots should differ by clock_stall+9+int(tail_raw0): 10/11/13/14 cycles.',
              'greedy_candidate':'Clock_stall1/tail1 permits uninterrupted current-warp progress; round-robin differs when several warps are ready.',
              'priority_candidates':['greedy then min physical warpID','greedy then max physical warpID','greedy then rotating priority','always rotating priority'],
              'holdout':'Use single-warps for timestamp/clock scaffold checks and two same-partition warps for discrimination; three/four and different-partition configurations are held out.',
              'reject_if':'Mismatch must remain visible; never pick a policy by closeness to complete FA performance.'},
            limitations=['Clock reads and instruction fetch can themselves constrain issue.',
                         'No observations yet establish equal readiness at a release barrier.',
                         'Even a passing synthetic trace model needs separate validation for mixed async FA instructions.',
                         'No arithmetic/reuse/bank model is inferred from NOP traces.'])
(p/'scheduler_clock_trace_static_audit.json').write_text(json.dumps(result,indent=2)+'\n')
print('SCHEDULER_TRACE_FOUR_CONTROLS_STATIC_PASS',flush=True)
