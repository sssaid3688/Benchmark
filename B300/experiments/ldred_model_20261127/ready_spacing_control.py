"""Change only producer issue spacing in the phase-stable failed prototype."""
from pathlib import Path
import hashlib,json,os,re,struct,subprocess
from run_ablation import monitored_run
from audit_ready_single import inspect_run
p=Path(__file__).resolve().parent;nv='/usr/local/cuda-13.0/bin/';sha=lambda b:hashlib.sha256(b).hexdigest()
pattern=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pattern,s)]
encode=lambda xs:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
src=p/'ready_phase_stable';raw=src.read_bytes();xs=parse((p/(src.name+'.sass')).read_text())
k=next(i for i,x in enumerate(xs) if x['pc']==0x290)
assert xs[k]['asm']=='SYNCS.PHASECHK.TRANS64.TRYWAIT P0, [UR4+0x2bc20], R12'
assert ((xs[k]['hi']>>41)&15)==1
code=encode(xs);assert raw.count(code)==1;at=raw.index(code)
resource=subprocess.check_output([nv+'cuobjdump','--dump-resource-usage',str(src)],text=True)
variants=[]
for delay in [2,3]:
    ys=[dict(x) for x in xs];ys[k]['hi']=(ys[k]['hi']&~(15<<41))|(delay<<41)
    new=raw[:at]+encode(ys)+raw[at+len(code):];dest=p/f'ready_spacing_d{delay}';assert not dest.exists()
    diff=[i for i,(a,b) in enumerate(zip(raw,new)) if a!=b];assert diff==[at+0x290+13]
    dest.write_bytes(new);dest.chmod(src.stat().st_mode)
    dis=subprocess.check_output([nv+'cuobjdump','--dump-sass',str(dest)],text=True);(p/(dest.name+'.sass')).write_text(dis)
    assert encode(parse(dis))==encode(ys)
    assert subprocess.check_output([nv+'cuobjdump','--dump-resource-usage',str(dest)],text=True)==resource
    assert '.entry' not in subprocess.check_output([nv+'cuobjdump','--dump-ptx',str(dest)],text=True)
    variants.append(dict(delay=delay,file=dest.name,sha256=sha(new),changed_byte=diff[0]))
plan=dict(status='Frozen before spacing-control launches',source=src.name,source_sha256=sha(raw),variants=variants,
          only_change='PHASECHK encoded delay1->2 or3; all other device/host bytes and resource usage identical',
          order=[2,3],mode='smoke: incomplete then completed state; stop each process on first failure',
          interpretation='A passing spacing diagnoses this scaffold only; not sufficient for a universal latency or FA parameter.',
          expected_failure_policy='Record only exact host predicate failure; no automatic rerun, no performance inference',full_FA_timing_used=False)
dest=p/'ready_spacing_plan.json';assert not dest.exists();dest.write_text(json.dumps(plan,indent=2)+'\n')
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1');env.pop('CUDA_FORCE_PTX_JIT',None);results=[]
for v in variants:
    prefix=p/f"ready_spacing_d{v['delay']}_smoke";folder=p/(prefix.name+'_outputs');assert not folder.exists();folder.mkdir()
    ok=True
    try:
        assert monitored_run([str(p/v['file']),str(folder),'smoke'],prefix,env,180)
    except RuntimeError:
        log=prefix.with_suffix('.log').read_text()
        assert 'BAD PREDICATE ' in log and 'CUDA ' not in log
        ok=False
    log=prefix.with_suffix('.log').read_text();records=[json.loads(s) for s in log.splitlines() if s.startswith('{')]
    if ok:
        assert len(records)==2 and 'READY_SINGLE_CHECK_ALL_PASS' in log
        row=dict(key=prefix.name,arm=v['file'],mode='smoke',records=records)
        configs,hashes=inspect_run(row)
        results.append(dict(delay=v['delay'],pass_all_outputs=True,attempted_launches=2,configs=configs,raw_sha256=hashes))
    else:
        assert not records and len(list(folder.iterdir()))==1
        results.append(dict(delay=v['delay'],pass_all_outputs=False,attempted_launches=1,
                            first_failure=next(s for s in log.splitlines() if s.startswith('BAD PREDICATE')),
                            valid_performance_samples=0))
    (p/'ready_spacing_results.json').write_text(json.dumps(dict(status='Correctness-spacing diagnostic only',results=results,
        full_FA_timing_used=False,new_hardware_parameter_accepted=False),indent=2)+'\n')
    print('READY_SPACING_RESULT',json.dumps(results[-1]),flush=True)
