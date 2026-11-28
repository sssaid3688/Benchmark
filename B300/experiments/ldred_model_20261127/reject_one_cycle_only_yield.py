"""Independent holdout rejects a next-cycle-only yield scheduling model.

Dominance proof: each changed raw bit is on an instruction whose successor
already has an issue dependency of at least two cycles. The candidate's
extra next-cycle exclusion is therefore redundant, for ANY identical
fallback rule that does not otherwise inspect raw yield state.
"""
from pathlib import Path
from dataclasses import asdict
import hashlib,json,re
from pipeline_cycle_bound import Edge
from dispatch_yield_candidate import simulate
from pipeline_modulo_solver import reservations
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
static=json.loads((p/'fp8_f2fp_yield_static_audit.json').read_text())
audit=json.loads((p/'fp8_f2fp_yield_audit.json').read_text())
assert audit['configurations']==72 and audit['all_equivalent_output_bytes_identical'] and not audit['full_FA_timing_used']
name='_Z11fp8_overlapILi3ELi1EEvPKmPmS2_iiffff'
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
variants={};sources=[]
for mode in ['all_raw1','all_raw0']:
    v=next(v for v in static['variants'] if v['mode']==mode);f=p/v['filename']
    assert sha(f.read_bytes())==v['sha256']
    sf=f.with_suffix('.sass');s=sf.read_text().split('Function : '+name)[1].split('Function : ')[0]
    rows=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
    variants[mode]=rows;sources.append(dict(mode=mode,cubin=f.name,cubin_sha256=v['sha256'],sass=sf.name,sass_sha256=sha(sf.read_bytes())))
a,b=[variants[m] for m in ['all_raw1','all_raw0']];assert len(a)==len(b);changed=[]
for x,y in zip(a,b):
    assert x['pc']==y['pc'] and x['asm']==y['asm'] and x['lo']==y['lo']
    if x['hi']!=y['hi']:
        assert x['hi']^y['hi']==1<<45 and (x['hi']>>41)&15==2
        assert x['asm'].startswith('F2FP.') and 0xae0<=x['pc']<0x1b00
        changed.append(dict(pc=hex(x['pc']),encoded_successor_delay=2,proposed_yield_exclusion=2,additional_constraint=0))
assert len(changed)==126

def graph(mode,roles):
    rows=variants[mode];nodes={};edges=[]
    for role in roles:
        lo,hi={'cvt':(0xae0,0x1b00),'fma':(0x250,0xa80)}[role]
        path=[r for r in rows if lo<=r['pc']<=hi]
        assert len(path)=={'cvt':259,'fma':132}[role]
        for r in path:
            n=f'{role}:{r["pc"]:x}';nodes[n]=dict(role=role,asm=r['asm'],**{'yield':(r['hi']>>45)&1})
        for i,r in enumerate(path):
            nxt=path[(i+1)%len(path)]
            edges.append(Edge(f'{role}:{r["pc"]:x}',f'{role}:{nxt["pc"]:x}',int(i+1==len(path)),max(1,(r['hi']>>41)&15),'encoded successor delay'))
    return nodes,edges

checks=[]
for roles in [('cvt',),('fma',),('cvt','fma'),('fma','cvt')]:
    for fallback in ['round_robin','youngest']:
        for offset in [0,7,31]:
            results=[]
            for mode in ['all_raw1','all_raw0']:
                nodes,edges=graph(mode,roles)
                r=simulate(nodes,edges,64,roles,lambda asm:reservations(asm,True),0,fallback,
                           initial_release={roles[-1]:offset})
                results.append(r)
            assert results[0]=={**results[1]}  # Metadata and every issued time identical.
            r=results[0];timing=sha(json.dumps(r['times'],separators=(',',':')).encode())
            checks.append(dict(roles=roles,fallback=fallback,initial_offset=offset,iterations=64,
                               timelines_identical=True,timeline_sha256=timing,finish_cycle=r['finish_cycle']))
base=next(r for r in audit['summary'] if r['mode']=='all_raw1')
changed_result=next(r for r in audit['summary'] if r['mode']=='all_raw0')
diff=lambda a,b:[a[0]-b[1],a[1]-b[0]]
mixed=diff(changed_result['mixed'],base['mixed']);single=diff(changed_result['CVT_alone'],base['CVT_alone'])
assert mixed[0]>70 and single[0]<0<single[1]
out=dict(status='REJECTED: next-cycle-only yield exclusion cannot explain independent mixed holdout',
         dominance_proof='All126 modified instructions already impose successor delay2; adding next-cycle exclusion cannot alter any eligible set, hence deterministic schedule stays identical for the same other policy inputs',
         changed_instruction_checks=changed,simulation_checks=checks,sources=sources,
         runtime_audit=dict(file='fp8_f2fp_yield_audit.json',sha256=sha((p/'fp8_f2fp_yield_audit.json').read_bytes())),
         predicted_mixed_delta_cycles_per_loop=0,measured_mixed_delta_range=mixed,
         measured_single_warp_delta_range=single,full_FA_timing_used=False,new_GPU_run=False,
         affected_candidate='dispatch_yield_candidate.py next-cycle-only exclusion plus raw-independent fallback',
         conclusion='Native candidate schedules from this rule cannot be accepted as a calibrated hardware policy or theoretical ceiling',
         limits=['Does not disprove raw0 single-cycle exclusion in single-warp delay1 controls',
                 'Does not identify whether missing effect is priority state, upstream dispatch, reservation timing or another control mechanism',
                 'Physical operand-read/cache effects still unmodeled; do not choose an alternative by matching FA time'])
f=p/'one_cycle_only_yield_rejection.json';assert not f.exists();f.write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps({k:v for k,v in out.items() if k not in ('changed_instruction_checks','simulation_checks','sources')},indent=2))
