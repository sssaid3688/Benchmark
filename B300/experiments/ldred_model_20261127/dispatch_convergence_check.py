"""Finite-window sensitivity of an unvalidated scheduler hypothesis."""
from pathlib import Path
import json
from pipeline_cycle_bound import Edge
from sass_schedule import read
from instruction_dispatch_model import simulate

p = Path(__file__).resolve().parent
loop = [x for x in read(p / 'warp_partition_probe.sass') if 0x340 <= x['pc'] <= 0x760]
assert len(loop) == 67
results = []
for warps in (2, 4):
    roles = [f'w{i}' for i in range(warps)]
    nodes, edges = {}, []
    for role in roles:
        for j, ins in enumerate(loop):
            n = f'{role}:{ins["pc"]:x}'
            nxt = f'{role}:{loop[(j + 1) % len(loop)]["pc"]:x}'
            nodes[n] = dict(ins, role=role)
            back = j + 1 == len(loop)
            edges.append(Edge(n, nxt, int(back), 10 if back else max(1, ins['stall']), 'candidate'))
    for gap in (0, 1, 4, 8, 16, 32):
        for count in (128, 1024, 4096):
            r = simulate(nodes, edges, count, roles, lambda asm: [], 'round_robin',
                         {role: i * gap for i, role in enumerate(roles)})
            ids = [r['names'].index(f'{role}:340') for role in roles]
            start, stop = count // 4, count - 1
            t = r['times']
            per_warp = [(t[stop][idx] - t[start][idx]) / (stop - start) for idx in ids]
            # Envelope contains all complete body instructions of all warps in
            # [start, stop). Unlike one warp's finite-window mean, this cannot
            # exceed the simulator's one-instruction/cycle issue capacity.
            lo = min(t[start][idx] for idx in ids)
            hi = max(t[stop][idx] for idx in ids)
            issue_work = (stop - start) * warps * len(loop)
            assert hi - lo >= issue_work
            results.append(dict(warps=warps, initial_release_gap=gap, iterations=count,
                                individual_warp_periods=per_warp,
                                all_warp_envelope_period=(hi - lo) / (stop - start),
                                pure_issue_lower_bound=warps * len(loop)))
out = dict(status='exploratory convergence check, not hardware validation',
           full_fa_time_used=False, results=results,
           interpretation='A single warp can briefly run faster while another falls behind. Use an all-warp window and verify convergence; none of these policy predictions is a proven FA cycle lower bound.')
(p / 'dispatch_convergence_check.json').write_text(json.dumps(out, indent=2) + '\n')
print(json.dumps(out, indent=2))
