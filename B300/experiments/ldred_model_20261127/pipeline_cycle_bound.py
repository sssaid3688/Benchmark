#!/usr/bin/env python3
"""Instruction/async-completion recurrence bound; no FA time is an input.

Edges mean t(dst, k+lag) >= t(src, k) + cycles. Zero-lag edges form a DAG.
We collapse that DAG between iteration boundaries and compute the exact
maximum cycle mean of the resulting unit-lag graph. Unknown delays default
to ZERO, so this is an optimistic conditional bound, not a fitted predictor.
"""
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, asdict
from fractions import Fraction
import argparse
import hashlib
import json
import re
from pathlib import Path
from dependency_model import get_path

ROOT = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Edge:
    src: str
    dst: str
    lag: int
    cycles: int
    reason: str


def build(parameters):
    spec = json.loads((ROOT / 'issue_resource_bound.json').read_text())
    sass = ROOT / 'ldred32.sass'
    assert hashlib.sha256(sass.read_bytes()).hexdigest() == spec['sass_sha256']
    rename = dict(softmax_g0='g0', softmax_g1='g1',
                  correction_no_rescale='corr', mma_controller='mma')
    paths = {rename[k]: get_path(sass, [(int(a, 16), int(b, 16))
                 for a, b in ranges]) for k, ranges in spec['path_ranges_hex'].items()}
    edges = []
    nodes = {}

    def node(role, pc):
        return f'{role}:{pc:x}'

    def add(src, dst, lag, cycles, reason):
        assert cycles >= 0 and lag in (0, 1)
        edges.append(Edge(src, dst, lag, cycles, reason))

    for role, path in paths.items():
        for ins in path:
            nodes[node(role, ins['pc'])] = dict(role=role, **ins)
        for i, ins in enumerate(path):
            nxt = path[(i + 1) % len(path)]
            delay=max(1, ins['stall']);reason='encoded_issue_delay'
            if parameters.get('forward_uniform_branch_issue',0) and ins['asm'].startswith('BRA.U '):
                target=int(re.search(r'0x([0-9a-f]+)',ins['asm'])[1],16)
                if target==nxt['pc'] and target>ins['pc'] and delay<parameters['forward_uniform_branch_issue']:
                    delay=parameters['forward_uniform_branch_issue'];reason='forward_uniform_taken_branch'
            add(node(role, ins['pc']), node(role, nxt['pc']),
                int(i + 1 == len(path)), delay, reason)

        # Register/read scoreboard tags are reused. Resolve the last setter
        # on the selected steady path, including the preceding iteration.
        setters = {}
        for ins in path:
            for kind in ('wrbar', 'rdbar'):
                if ins[kind] < 6:
                    setters[ins[kind]] = (ins, -1, kind)
        for ins in path:
            for bit in range(6):
                if not ins['wait'] & (1 << bit) or bit not in setters:
                    continue
                origin, iteration, kind = setters[bit]
                latency = 0
                if kind == 'wrbar':
                    if origin['asm'].startswith('SYNCS.PHASECHK'):
                        latency = parameters['ready_check']
                    elif origin['asm'].startswith('SHFL'):
                        latency = parameters['shuffle']
                    elif origin['asm'].startswith('MUFU.EX2'):
                        latency = parameters.get('ex2_result', 0)
                    elif origin['asm'].startswith('LDTM'):
                        latency = (parameters['stats_load_result']
                                   if origin['asm'].startswith('LDTM.x2 ')
                                   else parameters['tmem_load_result'])
                    elif origin['asm'].startswith('FENCE.VIEW.ASYNC.T'):
                        latency = parameters['store_wait_result']
                elif kind == 'rdbar':
                    if 'UTCQMMA' in origin['asm']:
                        latency = parameters.get('mma_operand_read', 0)
                    elif origin['asm'].startswith('UTCBAR'):
                        latency = parameters.get('commit_operand_read', 0)
                    elif 'UTCCP' in origin['asm']:
                        latency = parameters.get('cp_operand_read', 0)
                        # Each pair has mutually exclusive UP predicates.
                        # Use the EARLIER possible issuer as an optimistic
                        # bound, not the last syntactic scoreboard setter.
                        earlier = {0x29b0: 0x29a0, 0x2f20: 0x2f10}.get(origin['pc'])
                        if earlier is not None:
                            origin = next(i for i in path if i['pc'] == earlier)
                # A zero-latency edge adds no information beyond program order.
                if latency:
                    add(node(role, origin['pc']), node(role, ins['pc']),
                        -iteration, latency, 'scoreboard_result:' + origin['asm'].split()[0])
            for kind in ('wrbar', 'rdbar'):
                if ins[kind] < 6:
                    setters[ins[kind]] = (ins, 0, kind)

    # Backend service is separate from the issuing warp. Pipelined completion
    # tails do not occupy the initiation resource for their entire latency.
    mmas = [ins for ins in paths['mma'] if ins['asm'].startswith('UTCQMMA')]
    assert [ins['pc'] for ins in mmas] == [0x2be0, 0x2c70, 0x2d40, 0x2de0,
                                         0x33f0, 0x3430, 0x3470, 0x34c0]
    for i, ins in enumerate(mmas):
        name = node('tc', ins['pc'])
        nodes[name] = dict(role='tc', pc=ins['pc'], asm='K32 backend service')
        add(node('mma', ins['pc']), name, 0, 0, 'mma_command_precedes_service')
        add(name, node('tc', mmas[(i + 1) % len(mmas)]['pc']),
            int(i + 1 == len(mmas)), parameters['k32_service'], 'tensor_backend_service')

    for group in ('g0', 'g1'):
        add(node('tc', 0x2de0), node(group, 0x9b90), 0,
            parameters['k32_service'] + parameters['qk_completion_tail'], 'QK_to_S_wait_return')
    add(node('tc', 0x34c0), node('corr', 0x7d50), 0,
        parameters['k32_service'] + parameters['pv_completion_tail'], 'PV_to_O_wait_return')

    # DEFER_BLOCKING does not gate all later instructions. An independent
    # clock immediately after BAR demonstrably executes before last arrival.
    # Independent native BRA.U tests validate gating of the FOLLOWING
    # instruction for both outcomes, not the branch issue itself. Keep legacy
    # immediate joins available only for reproduction. New zero-tail edges
    # target G0 fallthrough / G1 taken-path successors explicitly.
    assert not (parameters.get('assume_immediate_named_join', False) and
                parameters.get('named_branch_gate', False))
    if parameters.get('named_branch_gate', False):
        audit = json.loads((ROOT / 'named_uniform_loaded_audit.json').read_text())
        assert audit['status'] == 'PASS' and audit['all_60_runtime_configs_correct']
        assert parameters['named_barrier_tail'] == 0
        for src in ('g0', 'g1'):
            for dst, pc in (('g0', 0x9c40), ('g1', 0x9ce0)):
                add(node(src, 0x9c20), node(dst, pc), 0, 0,
                    'named_barrier_gates_post_uniform_branch')
    elif parameters.get('assume_immediate_named_join', False):
        for src in ('g0', 'g1'):
            for dst in ('g0', 'g1'):
                add(node(src, 0x9c20), node(dst, 0x9c30), 0,
                    parameters['named_barrier_tail'], 'both_score_load_groups_join')
    else:
        assert not parameters['named_barrier_tail'], 'A nonzero named tail needs a validated gating point'

    # Native score loads use a completion barrier only on the second LDTM.
    # An independently calibrated first-load -> both-results constraint avoids
    # losing the first load's serialization when only scoreboard setters are
    # represented. This is an isolated pair-completion latency, NOT throughput.
    if parameters.get('score_pair_result', 0):
        for group in ('g0', 'g1'):
            add(node(group, 0x9bc0), node(group, 0x9c10), 0,
                parameters['score_pair_result'], 'two_score_loads_complete')

    def handoff(src_role, src_pc, dst_role, dst_pc, lag, reason, cluster=False):
        # C/max are CTA-local; P/O returns aggregate both CTAs onto SM0.
        # A measured go->return roundtrip is NOT a one-way value for either.
        parameter = 'cluster_return_handoff' if cluster else 'local_role_handoff'
        add(node(src_role, src_pc), node(dst_role, dst_pc), lag,
            parameters.get(parameter, parameters['cross_role_handoff']), reason)

    handoff('g0', 0xa440, 'corr', 0x7c90, 0, 'stats_C_ready')
    handoff('corr', 0x7d10, 'g0', 0xad30, 0, 'stats_C_slot_returned')
    handoff('g0', 0x9c90, 'g1', 0xacb0, 0, 'max_w_k_published_for_next_tile')
    handoff('g1', 0xacd0, 'g0', 0x9c70, 1, 'previous_max_read_allows_next_publish')
    for group in ('g0', 'g1'):
        handoff(group, 0xac00, 'mma', 0x2fb0, 1, 'P_k_ready_for_PV_k_in_mma_loop_k_plus_1', cluster=True)
    handoff('corr', 0x82f0, 'mma', 0x2f70, 1, 'single_O_buffer_returned', cluster=True)
    for edge in edges:
        assert edge.src in nodes and edge.dst in nodes, edge
    return nodes, edges


def collapse_zero_lag(nodes, edges):
    outgoing = defaultdict(list)
    degree = {n: 0 for n in nodes}
    delayed = []
    for e in edges:
        if e.lag:
            delayed.append(e)
        else:
            outgoing[e.src].append(e)
            degree[e.dst] += 1
    queue = deque(n for n, d in degree.items() if not d)
    order = []
    while queue:
        u = queue.popleft()
        order.append(u)
        for e in outgoing[u]:
            degree[e.dst] -= 1
            if not degree[e.dst]:
                queue.append(e.dst)
    assert len(order) == len(nodes), 'Zero-lag dependency cycle: incorrect model or deadlock'
    boundaries = sorted({e.dst for e in delayed})
    effective = []
    for start in boundaries:
        dist = {start: 0}
        pred = {}
        for u in order:
            if u not in dist:
                continue
            for e in outgoing[u]:
                value = dist[u] + e.cycles
                if value > dist.get(e.dst, -1):
                    dist[e.dst] = value
                    pred[e.dst] = e
        best = {}
        for e in delayed:
            if e.src not in dist:
                continue
            value = dist[e.src] + e.cycles
            if value <= best.get(e.dst, (-1, None))[0]:
                continue
            chain = [e]
            u = e.src
            while u != start:
                chain.append(pred[u])
                u = pred[u].src
            best[e.dst] = (value, list(reversed(chain)))
        effective.extend(dict(src=start, dst=dst, cycles=value, path=chain)
                         for dst, (value, chain) in best.items())
    return boundaries, effective


def maximum_cycle_mean(nodes, edges):
    """Karp DP with all vertices reachable at length zero, exact rationals."""
    n = len(nodes)
    dp = [{v: 0 for v in nodes}]
    for k in range(1, n + 1):
        row = {v: -10**18 for v in nodes}
        for e in edges:
            row[e['dst']] = max(row[e['dst']], dp[k - 1][e['src']] + e['cycles'])
        dp.append(row)
    mean = max(min(Fraction(dp[n][v] - dp[k][v], n-k) for k in range(n))
               for v in nodes)
    # Recover a positive cycle at mean-epsilon. Its exact mean must match.
    period = mean - Fraction(1, n * n * 2)
    dist = {v: Fraction(0) for v in nodes}
    pred = {}
    changed = None
    for _ in range(n):
        changed = None
        for e in edges:
            value = dist[e['src']] + e['cycles'] - period
            if value > dist[e['dst']]:
                dist[e['dst']] = value
                pred[e['dst']] = e
                changed = e['dst']
    assert changed is not None
    v = changed
    for _ in range(n):
        v = pred[v]['src']
    start = v
    cycle = []
    while True:
        cycle.append(pred[v])
        v = pred[v]['src']
        if v == start:
            break
    cycle.reverse()
    assert Fraction(sum(e['cycles'] for e in cycle), len(cycle)) == mean
    return mean, cycle


def self_test():
    # Two-stage feedback must divide by two iterations; a serial sum would
    # incorrectly report 1400. A separate 800-cycle resource loop dominates.
    ns = ['a', 'b', 'resource']
    es = [dict(src='a', dst='b', cycles=900), dict(src='b', dst='a', cycles=500),
          dict(src='resource', dst='resource', cycles=800)]
    assert maximum_cycle_mean(ns, es)[0] == 800
    assert maximum_cycle_mean(ns[:2], es[:2])[0] == 700


def evaluate(parameters):
    nodes, edges = build(parameters)
    boundaries, compressed = collapse_zero_lag(nodes, edges)
    period, certificate = maximum_cycle_mean(boundaries, compressed)
    full_path = [e for c in certificate for e in c['path']]
    result = dict(
        status='conditional optimistic recurrence bound, not full hardware prediction',
        parameters=parameters, instruction_and_backend_nodes=len(nodes),
        dependency_edges=len(edges), boundary_nodes=len(boundaries),
        recurrence_cycles=float(period), recurrence_exact=str(period),
        certificate_total_cycles=sum(e.cycles for e in full_path),
        certificate_iteration_distance=sum(e.lag for e in full_path),
        certificate_reasons=dict(Counter(e.reason for e in full_path)),
        certificate_path=[asdict(e) for e in full_path],
        assumptions=[
            'Native ResidualMask steady unmasked paths, skip O rescale',
            'Encoded issue delays remain effective on predicated instructions',
            'Independent ready-check and SHFL latency inference is transferable',
            'Tensor backend initiation service is 64 cycles/K32',
            'Unmeasured completion and handoff delays are zero by default',
            'Other SMSPs and peer CTA never arrive later (optimistic)',
            'Optional forward uniform-branch delay extrapolates independently tested local targets; backward/P branches unchanged',
            'Named branch gating is opt-in: only post-BRA.U successors receive zero-tail cross-warp edges; immediate join remains legacy',
            'Issue/ALU/XU port competition is NOT in the recurrence-only graph',
            'A max-cycle certificate proves the modeled lower bound, not model completeness',
        ])
    return nodes, edges, result


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--qk-tail', type=int, default=0)
    ap.add_argument('--pv-tail', type=int, default=0)
    ap.add_argument('--handoff', type=int, default=0)
    ap.add_argument('--local-handoff', type=int, default=None)
    ap.add_argument('--cluster-return', type=int, default=None)
    ap.add_argument('--named-tail', type=int, default=0)
    ap.add_argument('--legacy-immediate-named-join', action='store_true')
    ap.add_argument('--named-branch-gate', action='store_true')
    ap.add_argument('--forward-uniform-branch-issue', type=int, default=0)
    ap.add_argument('--load-result', type=int, default=0)
    ap.add_argument('--stats-load-result', type=int, default=0)
    ap.add_argument('--score-pair-result', type=int, default=0)
    ap.add_argument('--store-wait-result', type=int, default=0)
    ap.add_argument('--mma-operand-read', type=int, default=0)
    ap.add_argument('--cp-operand-read', type=int, default=0)
    ap.add_argument('--commit-operand-read', type=int, default=0)
    ap.add_argument('--ex2-result', type=int, default=0)
    ap.add_argument('--output', default='pipeline_cycle_bound.json')
    args = ap.parse_args()
    parameters = dict(ready_check=61, shuffle=26, k32_service=64,
                      qk_completion_tail=args.qk_tail, pv_completion_tail=args.pv_tail,
                      cross_role_handoff=args.handoff, named_barrier_tail=args.named_tail,
                      tmem_load_result=args.load_result, stats_load_result=args.stats_load_result,
                      score_pair_result=args.score_pair_result,
                      mma_operand_read=args.mma_operand_read,
                      cp_operand_read=args.cp_operand_read,
                      commit_operand_read=args.commit_operand_read,
                      ex2_result=args.ex2_result,
                      store_wait_result=args.store_wait_result,
                      assume_immediate_named_join=args.legacy_immediate_named_join,
                      named_branch_gate=args.named_branch_gate,
                      forward_uniform_branch_issue=args.forward_uniform_branch_issue)
    if args.local_handoff is not None:
        parameters['local_role_handoff'] = args.local_handoff
    if args.cluster_return is not None:
        parameters['cluster_return_handoff'] = args.cluster_return
    self_test()
    _, _, result = evaluate(parameters)
    (ROOT / args.output).write_text(json.dumps(result, indent=2))
    print(json.dumps({k: v for k, v in result.items() if k != 'certificate_path'}, indent=2))
