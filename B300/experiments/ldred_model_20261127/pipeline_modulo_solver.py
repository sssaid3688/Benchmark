#!/usr/bin/env python3
"""Feasibility of a one-tile periodic schedule, never a fitted FA prediction.

Exact modulo resource reservations close the finite-window boundary loophole.
Infeasibility applies ONLY to period-one schedules of this declared model.
Feasibility is NOT a performance ceiling and does not identify real latency.
"""
import argparse,json,re
from collections import defaultdict
import ortools
from ortools.sat.python import cp_model
from pipeline_cycle_bound import ROOT,build
from pipeline_issue_solver import port_interval

def reservations(asm,coupled):
    port,width=port_interval(asm)
    result=[(port,width)] if port else []
    op=re.sub(r'^@!?[A-Z0-9]+\s+','',asm).split()[0]
    if coupled and op.startswith(('FFMA2','FADD2','FMUL2','FMNMX')):
        result.append(('packed_max_shared',2))
    return result

def solve(period,seconds,ports,qk_tail=0,pv_tail=0,coupled=False,extra_parameters=None):
    params=dict(ready_check=61,shuffle=26,k32_service=64,qk_completion_tail=0,
        pv_completion_tail=0,cross_role_handoff=0,named_barrier_tail=0,
        tmem_load_result=0,stats_load_result=0,store_wait_result=0)
    params['qk_completion_tail']=qk_tail;params['pv_completion_tail']=pv_tail
    if extra_parameters:
        assert set(extra_parameters)<= {'tmem_load_result','stats_load_result','score_pair_result','local_role_handoff','cluster_return_handoff','named_barrier_tail','store_wait_result','mma_operand_read','cp_operand_read','commit_operand_read','named_branch_gate','forward_uniform_branch_issue','ex2_result'}
        assert all(isinstance(v,int) and v>=0 for v in extra_parameters.values())
        params.update(extra_parameters)
    nodes,edges=build(params)
    model=cp_model.CpModel()
    times={n:model.new_int_var(-2*period,3*period,n) for n in nodes}
    model.add(times['mma:2820']==0)
    for e in edges:model.add(times[e.dst]+e.lag*period>=times[e.src]+e.cycles)
    phases={};resources=defaultdict(list)
    for n,i in nodes.items():
        if i['role']=='tc':continue
        p=model.new_int_var(0,period-1,'phase/'+n);phases[n]=p
        model.add_modulo_equality(p,times[n]+2*period,period)
        for port,width in reservations(i['asm'],coupled) if ports else []:
            # Two neighboring copies enforce reservations across period wrap.
            for k in range(2):
                resources[port].append(model.new_fixed_size_interval_var(p+k*period,width,f'{port}/{k}/{n}'))
    model.add_all_different(list(phases.values()))
    for rs in resources.values():model.add_no_overlap(rs)
    solver=cp_model.CpSolver();solver.parameters.max_time_in_seconds=seconds
    solver.parameters.num_search_workers=4;solver.parameters.random_seed=1963
    status=solver.solve(model);feasible=status in (cp_model.FEASIBLE,cp_model.OPTIMAL)
    result=dict(period=period,status=solver.status_name(status),ports=ports,coupled_packed_max=coupled,
        solve_kind='feasibility_only_no_period_optimization',
        ortools_version=ortools.__version__,parameters=params,
        issue_instructions=len(phases),wall_seconds=solver.wall_time,
        response=solver.response_stats(),
        scope='One-tile-periodic schedules, each node within [-2T,3T] relative to MMA start',
        limitations=['One G0, G1, correction and MMA warp share an issue partition',
            'A feasible schedule is not a proven minimum or a hardware prediction',
            'Infeasibility is conditional on period-one and time-window assumptions',
            'Hardware delays not identified independently remain zero',
            'Coupled packed/max resource extrapolates tested FFMA2+FMNMX3 interference to their same-pipe operation families; FP8 conversion not added to this shared resource',
            'Throughput-based port initiation intervals are an additional assumption'])
    if feasible:
        got={n:solver.value(t) for n,t in times.items()}
        for e in edges:assert got[e.dst]+e.lag*period>=got[e.src]+e.cycles
        assert len({got[n]%period for n in phases})==len(phases)
        checks=defaultdict(list)
        for n in phases:
            for port,width in reservations(nodes[n]['asm'],coupled) if ports else []:
                for k in range(3):checks[port].append((got[n]%period+k*period,got[n]%period+k*period+width))
        for vals in checks.values():
            vals.sort();assert all(a[1]<=b[0] for a,b in zip(vals,vals[1:]))
        result['timeline']=got
    return result

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--period',type=int,default=1024)
    ap.add_argument('--seconds',type=float,default=50);ap.add_argument('--ports',action='store_true')
    ap.add_argument('--qk-tail',type=int,default=0);ap.add_argument('--pv-tail',type=int,default=0)
    ap.add_argument('--coupled-packed-max',action='store_true')
    ap.add_argument('--load-result',type=int,default=0)
    ap.add_argument('--stats-load-result',type=int,default=0)
    ap.add_argument('--score-pair-result',type=int,default=0)
    ap.add_argument('--local-handoff',type=int,default=0)
    ap.add_argument('--mma-operand-read',type=int,default=0)
    ap.add_argument('--cp-operand-read',type=int,default=0)
    ap.add_argument('--output',default='pipeline_modulo_solver.json');args=ap.parse_args()
    extra=dict(tmem_load_result=args.load_result,stats_load_result=args.stats_load_result,
               score_pair_result=args.score_pair_result,local_role_handoff=args.local_handoff,
               mma_operand_read=args.mma_operand_read,cp_operand_read=args.cp_operand_read)
    r=solve(args.period,args.seconds,args.ports,args.qk_tail,args.pv_tail,args.coupled_packed_max,extra)
    (ROOT/args.output).write_text(json.dumps(r,indent=2))
    print(json.dumps({k:v for k,v in r.items() if k not in ('timeline','response')},indent=2))
