#!/usr/bin/env python3
"""Finite-window optimal-issue model, conditional on static SMSP assignment.

Uses the recurrence graph, never FA timing data. Solver bounds and feasible
schedules are reported separately. The latter is NOT a throughput upper bound.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import ortools
from ortools.sat.python import cp_model
from pipeline_cycle_bound import ROOT, build


def port_interval(asm):
    op = re.sub(r'^@!?[A-Z0-9]+\s+', '', asm).split()[0]
    if op.startswith('MUFU.EX2'):
        return 'xu', 4
    if op.startswith(('FFMA2', 'FADD2', 'FMUL2')):
        return 'fp32', 2
    if op.startswith(('FFMA', 'FADD.', 'FMUL.')):
        return 'fp32', 1
    if op.startswith(('FMNMX', 'F2FP')):
        return 'alu', 2
    return None, 0


def feasible_hint(nodes, edges, periods, margin, include_ports):
    """Build a checked feasible schedule only to warm-start the optimizer."""
    keys = [(k,n) for k in range(periods+1) for n in nodes]
    outgoing=defaultdict(list)
    degree={key:0 for key in keys}
    earliest={key:0 for key in keys}
    earliest[0,'mma:2820']=margin
    for e in edges:
        for k in range(periods+1-e.lag):
            src=(k,e.src);dst=(k+e.lag,e.dst)
            outgoing[src].append((dst,e.cycles));degree[dst]+=1
    ready={key for key in keys if not degree[key]}
    resources=defaultdict(int)
    assigned={}
    while ready:
        candidates=[]
        for key in ready:
            info=nodes[key[1]]
            at=earliest[key]
            port,duration=port_interval(info['asm']) if info['role']!='tc' else (None,0)
            if info['role']!='tc':at=max(at,resources['issue'])
            if include_ports and port:at=max(at,resources[port])
            candidates.append((at,key,port,duration))
        at,key,port,duration=min(candidates)
        assigned[key]=at;ready.remove(key)
        if nodes[key[1]]['role']!='tc':resources['issue']=at+1
        if include_ports and port:resources[port]=at+duration
        for dst,weight in outgoing[key]:
            earliest[dst]=max(earliest[dst],at+weight)
            degree[dst]-=1
            if not degree[dst]:ready.add(dst)
    assert len(assigned)==len(keys)
    assert assigned[0,'mma:2820']==margin
    for e in edges:
        for k in range(periods+1-e.lag):
            assert assigned[k+e.lag,e.dst]>=assigned[k,e.src]+e.cycles
    return assigned


def solve(periods, parameters, seconds, include_ports):
    nodes, edges = build(parameters)
    model = cp_model.CpModel()
    margin = 5000
    horizon = margin + 5000 * (periods + 2)
    times = {(k, name): model.new_int_var(0, horizon, f'{k}/{name}')
             for k in range(periods + 1) for name in nodes}
    for e in edges:
        for k in range(periods + 1 - e.lag):
            model.add(times[k+e.lag, e.dst] >= times[k, e.src] + e.cycles)
    model.add(times[0, 'mma:2820'] == margin)
    resources = defaultdict(list)
    for (k, name), t in times.items():
        info = nodes[name]
        if info['role'] == 'tc':
            continue  # Already ordered by service edges, independent of issue.
        resources['issue'].append(model.new_fixed_size_interval_var(t, 1, f'issue/{k}/{name}'))
        port, duration = port_interval(info['asm'])
        if include_ports and port:
            resources[port].append(model.new_fixed_size_interval_var(t, duration, f'{port}/{k}/{name}'))
    for intervals in resources.values():
        model.add_no_overlap(intervals)
    span = model.new_int_var(0, horizon, 'window_span')
    model.add(span == times[periods, 'mma:2820'] - times[0, 'mma:2820'])
    hint=feasible_hint(nodes,edges,periods,margin,include_ports)
    hint_span=hint[periods,'mma:2820']-hint[0,'mma:2820']
    assert max(hint.values())<=horizon
    for key,t in times.items():model.add_hint(t,hint[key])
    model.add_hint(span,hint_span)
    model.add(span<=hint_span)
    model.minimize(span)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.num_search_workers = 4
    solver.parameters.random_seed = 1963
    status = solver.solve(model)
    feasible = status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    result = dict(status=solver.status_name(status), ortools_version=ortools.__version__,
        periods=periods, parameters=parameters, include_port_intervals=include_ports,
        variables=len(times), resource_intervals={k: len(v) for k,v in resources.items()},
        initial_hint_span=hint_span,
        wall_seconds=solver.wall_time, solver_response=solver.response_stats(),
        objective_best_bound=solver.best_objective_bound,
        window_average_lower_bound=solver.best_objective_bound / periods,
        feasible_window_span=solver.objective_value if feasible else None,
        feasible_window_average=solver.objective_value / periods if feasible else None,
        interpretation='Finite-window lower bound in the declared model; feasible schedule is not a lower bound',
        limitations=[
            'Assumes one G0, G1, correction and MMA warp share an SMSP',
            'Ignores all work of load/epilogue warps and other SMSPs/CTA contention',
            'Finite initial/final state is deliberately free/optimistic',
            'Arithmetic initiation intervals, when enabled, are treated as non-bursting issue reservations',
            'Unknown hardware latencies remain zero; no full FA measurements are inputs',
            'Best bound applies to this finite-window model; do not label feasible runtime as theoretical ceiling',
        ])
    if feasible:
        timeline = {str(k): {n: solver.value(t) for (j,n), t in times.items() if j == k}
                    for k in range(periods+1)}
        # Independently verify all graph edges and reservations in the solution.
        for e in edges:
            for k in range(periods+1-e.lag):
                assert timeline[str(k+e.lag)][e.dst] >= timeline[str(k)][e.src] + e.cycles
        check = defaultdict(list)
        for (k,n), t in times.items():
            if nodes[n]['role'] == 'tc':
                continue
            at = solver.value(t)
            check['issue'].append((at,at+1))
            port, size = port_interval(nodes[n]['asm'])
            if include_ports and port:
                check[port].append((at,at+size))
        for intervals in check.values():
            ordered = sorted(intervals)
            assert all(a[1] <= b[0] for a,b in zip(ordered,ordered[1:]))
        result['timeline'] = timeline
    return result


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--periods',type=int,default=4)
    ap.add_argument('--seconds',type=float,default=45)
    ap.add_argument('--ports',action='store_true')
    ap.add_argument('--output',default='pipeline_issue_solver.json')
    args=ap.parse_args()
    parameters=dict(ready_check=61,shuffle=26,k32_service=64,qk_completion_tail=0,
        pv_completion_tail=0,cross_role_handoff=0,named_barrier_tail=0,
        tmem_load_result=0,stats_load_result=0,store_wait_result=0)
    result=solve(args.periods,parameters,args.seconds,args.ports)
    (ROOT/args.output).write_text(json.dumps(result,indent=2))
    print(json.dumps({k:v for k,v in result.items() if k not in ('timeline','solver_response')},indent=2))
