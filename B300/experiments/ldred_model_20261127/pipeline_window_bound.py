"""Finite BAR-to-BAR windows with all causally enclosed native roles.

This relaxes everything outside the interval and does not assume a period-one
schedule. A proven minimum/best lower bound L across N consecutive phases
implies an optimistic average phase bound L/N. Measured FA time is not read.
"""
from pathlib import Path
from collections import defaultdict,deque,Counter
import argparse,json,math,hashlib
import ortools
from ortools.sat.python import cp_model
from pipeline_cycle_bound import build
from pipeline_modulo_solver import reservations
p=Path(__file__).resolve().parent

def enclose(nodes,edges,steps,roots,ends):
    assert steps>=1
    expanded={f'{name}@{k}':dict(value,iteration=k) for k in range(steps+1) for name,value in nodes.items()}
    candidates=[];forward=defaultdict(list);reverse=defaultdict(list)
    for k in range(steps+1):
        for e in edges:
            target=k+e.lag
            if target>steps:continue
            a,b=f'{e.src}@{k}',f'{e.dst}@{target}'
            candidates.append((a,b,e.cycles,e.reason));forward[a].append(b);reverse[b].append(a)
    starts=[f'{x}@0' for x in roots];finishes=[f'{x}@{steps}' for x in ends]
    def reachable(seed,adj):
        seen=set(seed);q=deque(seed)
        while q:
            for v in adj[q.popleft()]:
                if v not in seen:seen.add(v);q.append(v)
        return seen
    # Roots cannot issue before the last BAR arrival, from the independently
    # verified post-uniform-branch gates. Nodes causally after roots and before
    # the final BAR pair are necessarily inside the time interval.
    retained=reachable(starts,forward)&reachable(finishes,reverse)
    assert set(starts+finishes)<=retained
    selected={n:v for n,v in expanded.items() if n in retained}
    es=[e for e in candidates if e[0] in retained and e[1] in retained]
    return selected,es,starts,finishes

def greedy(nodes,edges):
    outgoing=defaultdict(list);degree={n:0 for n in nodes};earliest={n:0 for n in nodes}
    for a,b,d,_ in edges:outgoing[a].append((b,d));degree[b]+=1
    ready={n for n in nodes if not degree[n]};free=defaultdict(int);times={}
    while ready:
        options=[]
        for n in ready:
            req=[] if nodes[n]['role']=='tc' else [('issue',1)]+reservations(nodes[n]['asm'],True)
            at=max([earliest[n]]+[free[r] for r,_ in req]);options.append((at,n,req))
        at,n,req=min(options);ready.remove(n);times[n]=at
        for r,d in req:free[r]=at+d
        for b,d in outgoing[n]:
            earliest[b]=max(earliest[b],at+d);degree[b]-=1
            if not degree[b]:ready.add(b)
    assert len(times)==len(nodes),'Finite window must be acyclic'
    return times

def solve(steps,seconds,phase_cuts=False):
    parameters=json.loads((p/'pipeline_cycle_ex2_result.json').read_text())['parameters']
    native_nodes,native_edges=build(parameters)
    nodes,edges,roots,ends=enclose(native_nodes,native_edges,steps,
        ['g0:9c40','g1:9ce0'],['g0:9c20','g1:9c20'])
    hint=greedy(nodes,edges);upper=max(hint[x] for x in ends)
    model=cp_model.CpModel();times={n:model.new_int_var(0,upper,n) for n in nodes}
    ports=defaultdict(list)
    for n,t in times.items():
        if nodes[n]['role']!='tc':
            for port,width in [('issue',1)]+reservations(nodes[n]['asm'],True):
                ports[port].append(model.new_fixed_size_interval_var(t,width,port+'/'+n))
        model.add_hint(t,hint[n])
    for a,b,d,_ in edges:model.add(times[b]>=times[a]+d)
    for intervals in ports.values():model.add_no_overlap(intervals)
    finish=model.new_int_var(0,upper,'finish');model.add_max_equality(finish,[times[n] for n in ends])
    cut_record=None
    if phase_cuts:
        f=p/'pipeline_window_n1.json';cut_record=json.loads(f.read_text())
        assert cut_record['steps']==1 and cut_record['parameters']==parameters
        bound=cut_record['interval_lower_bound']
        previous=0
        for k in range(1,steps+1):
            boundary=model.new_int_var(0,upper,f'phase_end_{k}')
            model.add_max_equality(boundary,[times[f'g0:9c20@{k}'],times[f'g1:9c20@{k}']])
            model.add(boundary>=previous+bound);previous=boundary
        model.add(finish>=steps*bound)
        cut_record=dict(source=f.name,sha256=hashlib.sha256(f.read_bytes()).hexdigest(),
                        proven_single_phase_lower_bound=bound)
    model.add_hint(finish,upper);model.minimize(finish)
    solver=cp_model.CpSolver();solver.parameters.max_time_in_seconds=seconds
    solver.parameters.num_search_workers=4;solver.parameters.random_seed=1963
    status=solver.solve(model);feasible=status in (cp_model.FEASIBLE,cp_model.OPTIMAL)
    solver_lower=math.floor(solver.best_objective_bound)
    inherited_lower=steps*cut_record['proven_single_phase_lower_bound'] if cut_record else 0
    lower=max(solver_lower,inherited_lower)
    result=dict(status=solver.status_name(status),steps=steps,nodes=len(nodes),edges=len(edges),
        role_nodes=dict(Counter(v['role'] for v in nodes.values())),parameters=parameters,
        interval_lower_bound=lower,cycles_per_phase_lower_bound=lower/steps,
        solver_interval_lower_bound=solver_lower,inherited_phase_lower_bound=inherited_lower,
        feasible_interval=solver.objective_value if feasible else None,initial_hint=upper,
        wall_seconds=solver.wall_time,ortools_version=ortools.__version__,response=solver.response_stats(),
        full_fa_timing_used=False,period_one_assumed=False,roots=roots,endpoints=ends,
        valid_single_phase_cuts=cut_record,
        limitations=['Conditional native path and independent latency/port transfer assumptions remain',
            'One representative G0,G1,correction,MMA warp shares one SMSP; loader on another SMSP is omitted',
            'Unknown transfer tails and all work not causally enclosed are optimistic/free',
            'Lower bound applies to the selected repeated steady path; masked/prologue/tail iterations excluded',
            'Feasible interval divided by N is NOT a theoretical lower bound or actual prediction'])
    if feasible:
        got={n:solver.value(t) for n,t in times.items()}
        assert max(got[n] for n in ends)==solver.objective_value
        assert lower<=solver.objective_value
        if cut_record:
            previous=0
            for k in range(1,steps+1):
                current=max(got[f'g0:9c20@{k}'],got[f'g1:9c20@{k}'])
                assert current>=previous+cut_record['proven_single_phase_lower_bound']
                previous=current
        for a,b,d,_ in edges:assert got[b]>=got[a]+d
        check=defaultdict(list)
        for n,t in got.items():
            if nodes[n]['role']!='tc':
                for port,width in [('issue',1)]+reservations(nodes[n]['asm'],True):check[port].append((t,t+width))
        for intervals in check.values():
            intervals.sort();assert all(a[1]<=b[0] for a,b in zip(intervals,intervals[1:]))
        result['timeline']=got
    return result

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--steps',type=int,nargs='+',default=[1,2,4]);ap.add_argument('--seconds',type=float,default=45)
    ap.add_argument('--phase-cuts',action='store_true')
    args=ap.parse_args()
    for n in args.steps:
        r=solve(n,args.seconds,args.phase_cuts);(p/f'pipeline_window_{"cuts_" if args.phase_cuts else ""}n{n}.json').write_text(json.dumps(r,indent=2)+'\n',newline='\n')
        print(json.dumps({k:r[k] for k in ['steps','status','nodes','role_nodes','interval_lower_bound','cycles_per_phase_lower_bound','feasible_interval'] }),flush=True)
