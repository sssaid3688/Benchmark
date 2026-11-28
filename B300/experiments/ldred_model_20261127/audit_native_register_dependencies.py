"""Audit known arithmetic RAW constraints and uncalibrated FP8 packing gaps.

No FA time/performance input. A predicated write invalidates the reaching
definition rather than assuming that its predicate is true or false. Fixed
arithmetic latencies below come from already documented independent probes.
"""
from pathlib import Path
from collections import Counter
from dataclasses import asdict
import argparse,hashlib,json,re
from pipeline_cycle_bound import build
from pipeline_energetic_closure import expand_general
p=Path(__file__).resolve().parent
REG=re.compile(r'(?<![A-Z0-9_])(?:UR\d+|R\d+|UP\d+|P\d+)(?![A-Z0-9_])')

def regs(s):
    result=set(REG.findall(s))
    for m in re.finditer(r'\bR(\d+)\.F32x2',s):result.add('R'+str(int(m[1])+1))
    return result

def decode(asm):
    pred=asm.startswith('@');s=asm.split(None,1)[1] if pred else asm
    op,*rest=s.split(None,1);args=[a.strip() for a in rest[0].split(',')] if rest else []
    writes=set();reads=regs(s)
    if op.startswith(('ST','BAR.','BRA','FENCE.','NOP')):
        if op.startswith('STTM'):
            count=int(re.search(r'\.x(\d+)',op)[1]);base=int(re.search(r'R(\d+)',args[-1])[1])
            reads|={f'R{x}' for x in range(base,base+count)}
    elif op.startswith('LDTM'):
        count=int(re.search(r'\.x(\d+)',op)[1]);j=1 if '.STAT.' in op else 0
        base=int(re.search(r'R(\d+)',args[j])[1]);writes={f'R{x}' for x in range(base,base+count)}
        if j:writes|=regs(args[0])
        reads=regs(','.join(args[j+1:]))
    elif op.startswith('SHFL'):
        writes=regs(','.join(args[:2]));reads=regs(','.join(args[2:]))
    elif args:
        j=3 if op=='IADD3' else 2 if op.startswith(('ISETP','FSETP','UISETP','UPLOP3','PLOP3','ULOP3')) else 1
        writes=regs(','.join(args[:j]));reads=regs(','.join(args[j:]))
        if op.startswith(('FFMA2','FADD2','FMUL2')):
            writes|={f'R{int(r[1:])+1}' for r in list(writes) if r.startswith('R')}
    if pred:reads|=regs(asm.split(None,1)[0])
    latency=4 if op.startswith(('FFMA2','FADD2','FMNMX3')) else 14 if op=='MUFU.EX2' else None
    return pred,op,reads,writes,latency

def check_decoder():
    # Vector sources/destinations, broadcast source, reduction output, and
    # explicit packing C dependency are semantically different operands.
    a=decode('FFMA2 R44, R44.F32x2.HI_LO, UR7.F32, R85.reuse.F32')
    assert a[2]=={'R44','R45','UR7','R85'} and a[3]=={'R44','R45'}
    a=decode('LDTM.STAT.x32.MAX.F32 R86, R36, tmem[UR5]')
    assert a[2]=={'UR5'} and a[3]=={f'R{i}' for i in range(36,68)}|{'R86'}
    a=decode('STTM.x16 tmem[UR5], R4')
    assert a[2]=={f'R{i}' for i in range(4,20)}|{'UR5'} and not a[3]
    a=decode('F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C R4, R37, R36, R101')
    assert a[2]=={'R37','R36','R101'} and a[3]=={'R4'} and a[4] is None

def run(ready_override=None,output='native_register_dependency_audit.json'):
    check_decoder()
    params=json.loads((p/'pipeline_cycle_ex2_result.json').read_text())['parameters']
    if ready_override is not None:
        assert ready_override==0,'Only the documented unknown-latency relaxation is supported'
        params['ready_check']=ready_override
    nodes,edges=build(params)
    paths={role:sorted([(n,i) for n,i in nodes.items() if i['role']==role],key=lambda x:x[1]['pc']) for role in ('g0','g1')}
    expected={'LEA','SHF.L.U32','ISETP.NE.AND','SYNCS.PHASECHK.TRANS64.TRYWAIT','SEL','IADD3','SHFL.IDX',
              'BRA','R2UR','LDTM.STAT.x32.MAX.F32','NOP','IMAD.MOV.U32','FMNMX3.FTZ','BAR.SYNC.DEFER_BLOCKING',
              'BRA.U','STS','SYNCS.ARRIVE.TRANS64.A1T0','FSEL','LOP3.LUT','FSETP.NEU.FTZ.AND','HFMA2',
              'FMUL.FTZ','FFMA2','FMNMX.FTZ','FADD.FTZ','FADD2.FTZ.RM','MUFU.EX2','FADD2.FTZ','MOV',
              'FFMA2.FTZ','STTM.x2','F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C','FADD2','UPLOP3.LUT',
              'STTM.x16','FENCE.VIEW.ASYNC.T','SYNCS.ARRIVE.TRANS64.RED.A1T0','ULOP3.LUT','UIADD3',
              'PLOP3.LUT','UISETP.GT.U32.AND','LDS'}
    observed={decode(i['asm'])[1] for path in paths.values() for _,i in path};assert observed==expected
    uses=[];kills=Counter()
    for role,path in paths.items():
        definitions={}
        for iteration in [-1,0]:
            for name,i in path:
                pred,op,reads,writes,lat=decode(i['asm'])
                if iteration==0 and not pred:
                    for register in sorted(reads):
                        origin=definitions.get(register)
                        if origin is not None:
                            a,k,latency,producer_op=origin
                            if latency is not None or producer_op.startswith('F2FP.'):
                                uses.append(dict(src=a,dst=name,lag=-k,register=register,
                                                 known_latency=latency,producer_op=producer_op))
                for register in writes:
                    definitions[register]=None if pred else (name,iteration,lat,op)
                    if pred and iteration==0:kills[role]+=1
    names,index,out,_=expand_general(nodes,edges,layers=2);m=len(names)
    by_key={(e.src,e.dst,e.lag,e.cycles):j for j,e in enumerate(edges)}
    cache={};proofs={}
    for row in uses:
        a,b,lag=row['src'],row['dst'],row['lag'];key=f'{a}/{b}/{lag}'
        if a not in cache:
            distances=[-1]*len(out);distances[index[a]]=0;pred={}
            for u in range(index[a],len(out)):
                if distances[u]<0:continue
                for v,w in out[u]:
                    if distances[u]+w>distances[v]:distances[v]=distances[u]+w;pred[v]=(u,w)
            cache[a]=distances,pred
        distances,pred=cache[a];v=index[b]+lag*m
        if key not in proofs:
            gap=distances[v];assert gap>=0;chain=[]
            while v!=index[a]:
                u,w=pred[v];chain.append(by_key[names[u%m],names[v%m],v//m-u//m,w]);v=u
            chain.reverse();es=[edges[j] for j in chain]
            assert es[0].src==a and es[-1].dst==b and sum(e.lag for e in es)==lag
            assert sum(e.cycles for e in es)==gap and all(e.dst==es[j+1].src for j,e in enumerate(es[:-1]))
            proofs[key]=dict(src=a,dst=b,lag=lag,implied_minimum_cycles=gap,edge_indices=chain)
        row['proof']=key
        row['implied_minimum_cycles']=proofs[key]['implied_minimum_cycles']
    known=[r for r in uses if r['known_latency'] is not None]
    fp8=[r for r in uses if r['producer_op'].startswith('F2FP.')]
    missing=[r for r in known if r['implied_minimum_cycles']<r['known_latency']]
    sha=lambda b:hashlib.sha256(b).hexdigest()
    sources={n:sha((p/n).read_bytes()) for n in ['ldred32.sass','pipeline_cycle_bound.py','pipeline_cycle_ex2_result.json',
             'primitive_microbench_try0.fit.json','latency_microbench_try0.fit.json']}
    result=dict(status='PASS known arithmetic RAW constraints already implied' if not missing else 'NEW UNRESOLVED RAW CONSTRAINTS',
                scope='g0/g1 selected native ResidualMask steady paths; predicated definitions invalidate reaching source',
                source_sha256=sources,parameters=params,known_latency_register_uses=len(known),known_uses_by_opcode=dict(Counter(r['producer_op'] for r in known)),
                missing_known_constraints=missing,predicated_writes_conservatively_killed=dict(kills),
                fp8_register_uses=len(fp8),fp8_minimum_existing_gap=min(r['implied_minimum_cycles'] for r in fp8),
                fp8_gap_histogram=dict(sorted(Counter(r['implied_minimum_cycles'] for r in fp8).items())),
                fp8_latency_parameter_accepted=False,register_uses=uses,path_proofs=proofs,
                original_graph_edges=[asdict(e) for e in edges],full_FA_timing_used=False,GPU_launched=False,new_FA_parameters=[],
                limitations=['Known4-cycle packed FMA/add/max3 family transfer retains existing calibration assumptions.',
                             'Does not calibrate RF port contention, read admission, warp arbitration, or variable resource latency.',
                             'An existing FP8 gap is not a measured conversion latency; unknown latency remains unknown.',
                             'Predicated consumers are omitted; predicated writers kill prior candidates to avoid assuming outcomes.',
                             'Scalar FP32/integer families without matched independent latency are not assigned new latency here.'])
    dest=p/output;assert not dest.exists()
    dest.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ['register_uses','path_proofs','original_graph_edges','source_sha256','limitations']},indent=2))
    assert not missing

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--ready-override',type=int);ap.add_argument('--output',default='native_register_dependency_audit.json')
    args=ap.parse_args();run(args.ready_override,args.output)
