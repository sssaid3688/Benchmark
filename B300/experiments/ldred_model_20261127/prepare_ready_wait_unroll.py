"""Freeze a prospective single-check model on untested loop bodies.

Candidate38 cycles and a10-cycle taken loop branch explain the64-check source
stream. They are NOT accepted until these independent16/32/128-body checks.
"""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;nv='/usr/local/cuda-13.0/bin/';sha=lambda b:hashlib.sha256(b).hexdigest()
source=(p/'ready_wait_mode.cu').read_text();assert source.count('j<64')==1 and source.count('64*iterations*complete')==1
assert source.count('std::vector<int>{1,4,8,16}')==1
pattern=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pattern,s)]
encode=lambda xs:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
records=[]
for count in [16,32,128]:
    stem=f'ready_wait_unroll_{count}';src=p/(stem+'.cu');assert not src.exists()
    src.write_text(source.replace('j<64',f'j<{count}').replace('64*iterations*complete',f'{count}*iterations*complete').replace('std::vector<int>{1,4,8,16}','std::vector<int>{1,4}'))
    test=p/(stem+'_test');cmd=[nv+'nvcc','-std=c++17','-O3','-gencode=arch=compute_103a,code=sm_103a',str(src),'-o',str(test)]
    r=subprocess.run(cmd,capture_output=True,text=True);(p/(stem+'_build.log')).write_text(r.stdout+r.stderr);assert r.returncode==0,r.stderr
    sass=subprocess.check_output([nv+'cuobjdump','--dump-sass',str(test)],text=True);(p/(stem+'_test.sass')).write_text(sass)
    xs=parse(sass);assert sass.count('Function :')==1
    targets=[x for x in xs if x['asm'].startswith('SYNCS.PHASECHK.TRANS64 ')];assert len(targets)==count
    back=[]
    for x in xs:
        if x['asm'].startswith('BRA.U'):
            m=re.search(r'0x([0-9a-f]+)',x['asm']);assert m
            if int(m[1],16)<x['pc']:back.append((x,int(m[1],16)))
    assert len(back)==1;last,first_pc=back[0]
    loop=[x for x in xs if first_pc<=x['pc']<=last['pc']]
    assert sum('PHASECHK' in x['asm'] for x in loop)==count
    assert not any(re.match(r'(?:@\S+ )?(?:LDL|STL|LDG|STG|LDS|STS)',x['asm']) for x in loop)
    raw=test.read_bytes();code=encode(xs);assert raw.count(code)==1;ys=[]
    for x in xs:
        y=dict(x)
        if x in targets:
            assert not x['hi']&256;y['hi']|=256;y['asm']=x['asm'].replace('SYNCS.PHASECHK.TRANS64 ','SYNCS.PHASECHK.TRANS64.TRYWAIT ',1)
        ys.append(y)
    patched=raw.replace(code,encode(ys));assert len(raw)==len(patched) and sum(a!=b for a,b in zip(raw,patched))==count
    exe=p/(stem+'_try');exe.write_bytes(patched);exe.chmod(test.stat().st_mode)
    out=subprocess.check_output([nv+'cuobjdump','--dump-sass',str(exe)],text=True);(p/(stem+'_try.sass')).write_text(out);assert parse(out)==ys
    assert '.entry' not in subprocess.check_output([nv+'cuobjdump','--dump-ptx',str(exe)],text=True)
    resource=subprocess.check_output([nv+'cuobjdump','--dump-resource-usage',str(exe)],text=True)
    assert resource==subprocess.check_output([nv+'cuobjdump','--dump-resource-usage',str(test)],text=True)
    assert 'LOCAL:0' in resource and 'STACK:0' in resource
    t=0;bars={};periods=[]
    for k in range(8):
        start=t
        for x in loop:
            h=x['hi'];t=max([t]+[bars.get(i,0) for i in range(6) if (h>>52)&(1<<i)])
            if (h>>46)&7<6:bars[(h>>46)&7]=t+(38 if 'PHASECHK' in x['asm'] else 0)
            t+=max(1,(h>>41)&15,10 if x['pc']==last['pc'] else 0)
        periods.append(t-start)
    assert len(set(periods[-4:]))==1
    records.append(dict(checks=count,filename=exe.name,sha256=sha(exe.read_bytes()),command=cmd,
                        source_sha256=sha(src.read_bytes()),test_binary_sha256=sha(raw),mode_bit_differences=count,
                        resources=resource,first_pc=first_pc,last_pc=last['pc'],loop=loop,
                        predicted_cycles_per_outer_iteration=periods[-1],predicted_cycles_per_check=periods[-1]/count))
plan=dict(status='FROZEN BEFORE ANY UNROLL HOLDOUT GPU LAUNCH',candidate_ready_result_cycles=38,candidate_taken_loop_branch_cycles=10,
          calibration_body_checks=64,heldout_body_checks=[16,32,128],active_warps=[1,4],warmups=10,samples=10,
          training_iterations=[16,256],heldout_iterations=64,order=[16,32,128,128,32,16],records=records,
          per_check_slope_absolute_tolerance_cycles=.02,all_heldout_window_tolerance_cycles=128,
          acceptance_scope='Single active warp and four warps in different modulo-four partitions only.',
          note='Different loop bodies are predictive holdouts, not a single-variable opcode ablation. No correction to parameters from holdout residuals.',
          full_FA_timing_used=False,SourceCounters=False,globaltimer=False)
(p/'ready_wait_unroll_plan.json').write_text(json.dumps(plan,indent=2)+'\n')
print('FROZEN_UNROLL_PREDICTIONS',[(r['checks'],r['predicted_cycles_per_outer_iteration']) for r in records],flush=True)
