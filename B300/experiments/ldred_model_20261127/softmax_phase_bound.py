#!/usr/bin/env python3
"""Lower bound between adjacent score-load barriers, using native SASS.

The two groups cannot cross the next barrier until both have executed the
selected paths. All other roles and unknown latencies are optimistic/free.
This avoids treating an arbitrary feasible schedule as a performance ceiling.
"""
from collections import defaultdict
import argparse
import json
import ortools
from ortools.sat.python import cp_model
from pipeline_cycle_bound import ROOT, build
from pipeline_modulo_solver import reservations


def phase_graph(extra_parameters=None):
    parameters=dict(ready_check=61,shuffle=26,k32_service=64,
        qk_completion_tail=0,pv_completion_tail=0,cross_role_handoff=0,
        named_barrier_tail=0,tmem_load_result=0,stats_load_result=0,store_wait_result=0)
    if extra_parameters:
        assert set(extra_parameters)<= {"tmem_load_result","score_pair_result","local_role_handoff","named_barrier_tail","assume_immediate_named_join","named_branch_gate","forward_uniform_branch_issue","ex2_result"}
        parameters.update(extra_parameters)
    assert parameters.get('assume_immediate_named_join', False) or parameters.get('named_branch_gate', False), (
        'Select verified post-BRA gating or explicit legacy immediate join.')
    all_nodes,all_edges=build(parameters)
    nodes={n:v for n,v in all_nodes.items() if v['role'] in ('g0','g1')}
    if parameters.get('named_branch_gate', False):
        # Relax away each boundary BRA.U entirely: its issue time relative to
        # last arrival was not measured. The post-branch successor cannot
        # precede BAR(k) quorum, so phase roots are at least zero. Removing
        # branch work/delays is optimistic, not a new timing constant.
        nodes={n:v for n,v in nodes.items() if v['pc']!=0x9c30}
    # The phase starts after BAR(k). Instructions after BAR belong to k;
    # the load prefix ending at BAR belongs to k+1.
    offset={n:int(v['pc']<0x9c30) for n,v in nodes.items()}
    edges=[e for e in all_edges if e.src in nodes and e.dst in nodes
           and offset[e.dst]-offset[e.src]==e.lag]
    return parameters,nodes,edges


def greedy(nodes,edges,ports,coupled=False):
    outgoing=defaultdict(list);degree={n:0 for n in nodes};earliest={n:0 for n in nodes}
    for e in edges:
        outgoing[e.src].append(e);degree[e.dst]+=1
    ready={n for n in nodes if not degree[n]};resources=defaultdict(int);times={}
    while ready:
        candidates=[]
        for n in ready:
            req=reservations(nodes[n]['asm'],coupled) if ports else []
            at=max([earliest[n],resources['issue']]+[resources[port] for port,width in req])
            candidates.append((at,n,req))
        at,n,req=min(candidates);ready.remove(n);times[n]=at
        resources['issue']=at+1
        for port,width in req:resources[port]=at+width
        for e in outgoing[n]:
            earliest[e.dst]=max(earliest[e.dst],at+e.cycles);degree[e.dst]-=1
            if not degree[e.dst]:ready.add(e.dst)
    assert len(times)==len(nodes),'Invalid phase DAG'
    return times


def solve(seconds,ports,coupled=False,extra_parameters=None):
    params,nodes,edges=phase_graph(extra_parameters);model=cp_model.CpModel()
    hint=greedy(nodes,edges,ports,coupled)
    endpoint_extra=0 if params.get('named_branch_gate',False) else 1
    hint_finish=max(hint['g0:9c20'],hint['g1:9c20'])+endpoint_extra
    times={n:model.new_int_var(0,hint_finish,n) for n in nodes}
    resources=defaultdict(list)
    for n,t in times.items():
        resources['issue'].append(model.new_fixed_size_interval_var(t,1,'issue/'+n))
        for port,width in reservations(nodes[n]['asm'],coupled) if ports else []:
            resources[port].append(model.new_fixed_size_interval_var(t,width,port+'/'+n))
    for e in edges:model.add(times[e.dst]>=times[e.src]+e.cycles)
    for intervals in resources.values():model.add_no_overlap(intervals)
    finish=model.new_int_var(0,hint_finish,'finish')
    model.add_max_equality(finish,[times['g0:9c20']+endpoint_extra,times['g1:9c20']+endpoint_extra])
    model.minimize(finish)
    for n,t in times.items():model.add_hint(t,hint[n])
    model.add_hint(finish,hint_finish)
    solver=cp_model.CpSolver();solver.parameters.max_time_in_seconds=seconds
    solver.parameters.num_search_workers=4;solver.parameters.random_seed=1963
    status=solver.solve(model);feasible=status in (cp_model.OPTIMAL,cp_model.FEASIBLE)
    result=dict(status=solver.status_name(status),ortools_version=ortools.__version__,
        parameters=params,ports=ports,coupled_packed_max=coupled,phase_instructions=len(nodes),phase_edges=len(edges),
        conditional_lower_bound=solver.best_objective_bound,
        feasible_phase_cycles=solver.objective_value if feasible else None,
        initial_hint=hint_finish,wall_seconds=solver.wall_time,response=solver.response_stats(),
        scope=('Conditional post-BRA phase: boundary branch work removed, BAR issue to next BAR issue'
               if params.get('named_branch_gate',False) else 'LEGACY immediate named-barrier join assumption'),
        limitations=['Assumes one G0 and one G1 warp share an SMSP',
            'Unknown TMEM, shared-memory, barrier-transfer and release costs omitted',
            'Port model assumes non-bursting initiation intervals inferred from independent throughput',
            'P-predicate encoded waits have an independent check; UP remains conditional',
            'Only the solver LOWER BOUND can be used as an optimistic phase bound'])
    if feasible:
        got={n:solver.value(t) for n,t in times.items()}
        for e in edges:assert got[e.dst]>=got[e.src]+e.cycles
        check=defaultdict(list)
        for n,at in got.items():
            check['issue'].append((at,at+1))
            for port,width in reservations(nodes[n]['asm'],coupled) if ports else []:
                check[port].append((at,at+width))
        for vals in check.values():
            vals.sort();assert all(a[1]<=b[0] for a,b in zip(vals,vals[1:]))
        result['timeline']=got
    return result


if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--seconds',type=float,default=45)
    ap.add_argument('--ports',action='store_true');ap.add_argument('--output',default='softmax_phase_bound.json')
    ap.add_argument('--load-result',type=int,default=0)
    ap.add_argument('--score-pair-result',type=int,default=0)
    ap.add_argument('--local-handoff',type=int,default=0)
    ap.add_argument('--coupled-packed-max',action='store_true')
    ap.add_argument('--legacy-immediate-named-join',action='store_true')
    ap.add_argument('--named-branch-gate',action='store_true')
    ap.add_argument('--forward-uniform-branch-issue',type=int,default=0)
    args=ap.parse_args()
    extra=dict(tmem_load_result=args.load_result,score_pair_result=args.score_pair_result,local_role_handoff=args.local_handoff,
               assume_immediate_named_join=args.legacy_immediate_named_join,
               named_branch_gate=args.named_branch_gate,
               forward_uniform_branch_issue=args.forward_uniform_branch_issue)
    result=solve(args.seconds,args.ports,args.coupled_packed_max,extra)
    (ROOT/args.output).write_text(json.dumps(result,indent=2))
    print(json.dumps({k:v for k,v in result.items() if k not in ('timeline','response')},indent=2))
