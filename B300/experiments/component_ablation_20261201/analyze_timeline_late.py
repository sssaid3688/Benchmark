"""CPU-only, metadata-driven analysis of completed late-window captures.

No execution or overwrite by default. --write creates a new analysis directory.
Refuses interrupted/interfered series. Never imports the legacy analyzer, whose
module-level code writes early-window files and assumes tiles 8..23.
"""
import argparse
import functools
import json
import math
from pathlib import Path
import statistics

P = Path(__file__).resolve().parent
PAIRS = {
    0: [(0, 1, 'K_wait'), (2, 3, 'QK_submit_program_span')],
    1: [(0, 1, 'O_slot_wait'), (2, 3, 'P_slot_wait'), (5, 7, 'PV_submit_program_span'), (8, 9, 'V_wait')],
    2: [(0, 1, 'S_wait'), (1, 2, 'score_load_and_group_barrier'), (2, 7, 'score_ready_to_P_release'), (7, 9, 'tail_chain_C_wait')],
    6: [(0, 1, 'S_wait'), (1, 2, 'score_load_and_group_barrier'), (2, 7, 'score_ready_to_P_release'), (7, 9, 'tail_chain_C_wait')],
    10: [(0, 1, 'stats_wait'), (4, 5, 'O_wait'), (6, 7, 'rescale_body_if_taken')],
    14: [(0, 1, 'K_empty_slot_wait'), (2, 3, 'K_TMA_issue_program_span'), (4, 5, 'V_empty_slot_wait'), (6, 7, 'V_TMA_issue_program_span')],
}


def stat(values):
    return dict(n=len(values), min_ns=min(values), median_ns=statistics.median(values), max_ns=max(values),
                zero_ns_unresolved_count=sum(x == 0 for x in values)) if values else None


def summarize(row):
    meta = row['sampling']; first = meta['first_tile']; count = meta['tile_count']
    s = {tuple(v[:4]): v[4] for v in row['stamps']}
    assert len(s) == len(row['stamps']) and s
    times = sorted(set(s.values())); gaps = [b-a for a, b in zip(times, times[1:]) if b > a]
    grid = functools.reduce(math.gcd, gaps) if gaps else None
    phases = []
    for peer in (0, 1):
        for role, spans in PAIRS.items():
            for a, b, label in spans:
                values = [s[peer, role, t, b]-s[peer, role, t, a] for t in range(first, first+count)
                          if (peer, role, t, a) in s and (peer, role, t, b) in s]
                if values:
                    assert min(values) >= 0, (row['key'], peer, role, label)
                    phases.append(dict(peer=peer, role=role, phase=label, **stat(values)))
    periods = [s[0, 0, t+1, 2]-s[0, 0, t, 2] for t in range(first, first+count-1)
               if (0, 0, t+1, 2) in s and (0, 0, t, 2) in s]
    assert not periods or min(periods) >= 0
    flags = row['correction_flags']; assert flags
    rescale = []
    for peer in (0, 1):
        values = [f[3] for f in flags if f[0] == peer]
        rescale.append(dict(peer=peer, captured_decisions=len(values), rescale_taken=sum(values),
                            sampled_rate=sum(values)/len(values)))
    lead = []
    for peer in (0, 1):
        same_tile = []
        discrete = []
        censored = 0
        for t in range(first, first+count):
            qk = s.get((0, 0, t, 2))
            if qk is None: continue
            issued = s.get((peer, 14, t, 3))
            if issued is not None:
                same_tile.append(qk-issued)
            # A captured later issue after this QK timestamp is needed to avoid
            # treating the window's last visible K issue as the actual frontier.
            earlier = [(k, ts) for (p, r, k, slot), ts in s.items() if (p, r, slot) == (peer, 14, 3) and ts <= qk]
            later = [ts for (p, r, k, slot), ts in s.items() if (p, r, slot) == (peer, 14, 3) and ts > qk]
            if earlier and later:
                frontier = max(earlier, key=lambda x: x[1])[0]
                discrete.append(dict(qk_tile=t, latest_completed_issue_tile=frontier, issue_index_lead=frontier-t))
            else: censored += 1
        lead.append(dict(peer=peer, same_tile_issue_end_to_qk_submit=stat(same_tile),
                         uncensored_frontier_samples=discrete, boundary_censored_samples=censored,
                         interpretation='TMA issue progress only, not HBM completion or resident-ready tiles. Same-tile lead is signed; the post-issue timestamp may itself be delayed.'))
    return dict(key=row['key'], q=row['q'], kind=row['kind'], arm=row['arm'], sampling=meta,
                observed_timestamp_grid_gcd_ns=grid, phases=phases, qk_submit_period=stat(periods),
                sampled_rescale_rate=sum(f[3] for f in flags)/len(flags), rescale_by_peer=rescale,
                loader_issue_lead=lead, physical_smids=row['smids'],
                limitation='Last launch, one CTA pair and one warp/lane per role; not a device-wide or whole-sequence frequency.')


def clocks_for(rows, runs_dir):
    result = []
    for row in rows:
        path = runs_dir / (row['key'] + '.telemetry.jsonl')
        if not path.exists():
            result.append(dict(key=row['key'], telemetry_missing=True)); continue
        observations = [json.loads(line) for line in path.read_text().splitlines()]
        assert all(not obs['foreign'] for obs in observations), 'Foreign tasks invalidate formal perturbation estimates'
        active = []
        for obs in observations:
            fields = [x.strip() for x in obs['gpu'].split(',')]
            if len(fields) == 6 and float(fields[0]) >= 50:
                active.append([float(x) for x in fields])
        result.append(dict(key=row['key'], active_samples=len(active),
                           active_sm_MHz_range=[min(x[1] for x in active), max(x[1] for x in active)] if active else None,
                           active_mem_MHz_range=[min(x[2] for x in active), max(x[2] for x in active)] if active else None,
                           active_power_W_range=[min(x[3] for x in active), max(x[3] for x in active)] if active else None,
                           note='Telemetry spans the process, including preparation; it is not a per-kernel counter.'))
    return result


def plot(row, perturbation, out, clock_reviewed):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch
    first, count = row['sampling']['first_tile'], row['sampling']['tile_count']
    s = {tuple(v[:4]): v[4] for v in row['stamps']}; origin = min(s.values())
    colors = dict(wait='#a5adb9', submit='#397bbf', softmax='#159c94', tail='#9e70b1', rescale='#e1933b')
    roles = [(0, 14, 'Peer 0 loader'), (1, 14, 'Peer 1 loader'), (0, 0, 'Leader QK control'), (0, 1, 'Leader PV control'),
             (0, 2, 'Peer 0 softmax G0'), (0, 6, 'Peer 0 softmax G1'), (1, 2, 'Peer 1 softmax G0'), (1, 6, 'Peer 1 softmax G1'),
             (0, 10, 'Peer 0 correction'), (1, 10, 'Peer 1 correction')]
    fig, ax = plt.subplots(figsize=(16, 7.2))
    for y, (peer, role, _) in enumerate(roles):
        if role == 14: spans = [(0, 1, 'wait'), (2, 3, 'submit'), (4, 5, 'wait'), (6, 7, 'submit')]
        elif role == 0: spans = [(0, 1, 'wait'), (2, 3, 'submit')]
        elif role == 1: spans = [(0, 1, 'wait'), (2, 3, 'wait'), (5, 7, 'submit')]
        elif role in (2, 6): spans = [(0, 1, 'wait'), (1, 7, 'softmax'), (7, 9, 'tail')]
        else: spans = [(0, 1, 'wait'), (4, 5, 'wait'), (6, 7, 'rescale')]
        for tile in range(first, first+count):
            labelled = False
            for a, b, cat in spans:
                if (peer, role, tile, a) not in s or (peer, role, tile, b) not in s: continue
                start, end = s[peer, role, tile, a], s[peer, role, tile, b]
                if end <= start: continue  # unresolved zero-duration samples remain counted in JSON
                ax.broken_barh([((start-origin)/1000, (end-start)/1000)], (y-.32, .64),
                               facecolors=colors[cat], edgecolor='white', linewidth=.35)
                if cat in ('softmax', 'submit', 'rescale') and not labelled:
                    ax.text((start-origin)/1000, y-.36, str(tile), fontsize=6, color='#444444'); labelled=True
    ax.set_yticks(range(len(roles)), [x[2] for x in roles]); ax.invert_yaxis()
    ax.set_xlabel('Observed globaltimer time from first sample (microseconds)')
    overhead = perturbation['best_latency_overhead_pct']
    note = f'Paired whole-kernel best latency change: {overhead:+.2f}%' if clock_reviewed else 'Clock telemetry review pending; latency ratio is not a formal perturbation estimate'
    ax.set_title(f'B300 FA: one sampled CTA pair, KV tiles {first}-{first+count-1}, S={row["q"]}\n'
                 f'{note}. Submit spans are not asynchronous MMA execution times.', loc='left', fontsize=11, pad=14)
    ax.grid(axis='x', alpha=.2); ax.set_axisbelow(True)
    ax.legend(handles=[Patch(color=colors[c], label=l) for c, l in [('wait', 'Observed wait / scheduling'),
        ('submit', 'Submit-side program interval'), ('softmax', 'S return / score load / softmax to P release'),
        ('tail', 'Softmax tail / chain / C wait'), ('rescale', 'O rescale body, when taken')]],
        loc='upper center', bbox_to_anchor=(.5, -.12), ncol=3, frameon=False, fontsize=8)
    smids = {peer: sorted({x[2] for x in row['smids'] if x[0] == peer}) for peer in (0, 1)}
    caption = (f'Sample: head 0, batch 0, one warp/lane per role; physical SM IDs {smids}. Last launch only. '
               'Instrumented scheduling, not native component costs. Zero-ns spans are unresolved and omitted from bars.\n'
               'Each window is a separate run; early tiles 8-23 and later windows do not establish whole-sequence correction frequency. '
               'No NCU/SourceCounters used; exp subintervals are not separately interpreted.')
    fig.text(.01, -.025, caption, fontsize=8, va='top')
    fig.tight_layout()
    for suffix in ('png', 'svg'):
        fig.savefig(out / f'pipeline_timeline_tile{first}.{suffix}', dpi=180, bbox_inches='tight')
    plt.close(fig)
    return dict(key=row['key'], first_tile=first, count=count, physical_smids=smids, caption=caption)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--runs-dir', type=Path, default=P / 'timeline_late_runs')
    ap.add_argument('--out-dir', type=Path, default=P / 'timeline_late_analysis')
    ap.add_argument('--early-summary', type=Path, default=P / 'timeline_summary.json')
    ap.add_argument('--write', action='store_true')
    ap.add_argument('--clock-telemetry-reviewed', action='store_true',
                    help='Root reviewed paired records and confirmed a consistent exclusive clock/power regime')
    args = ap.parse_args()
    if not args.write:
        print(json.dumps(dict(status='PLAN_ONLY_CPU', input=str(args.runs_dir), output=str(args.out_dir),
                              windows='TL2 metadata, never hardcoded tiles 8-23', refuses_stopped_series=True,
                              plot_label='program spans, sampled-window scope, measured disturbance and clock-review status'), indent=2)); return
    assert not args.out_dir.exists(), 'Do not overwrite earlier analysis or plots'
    assert not (args.runs_dir / 'timeline_stopped.json').exists(), 'Interfered/incomplete series is isolated, not formal evidence'
    complete = json.loads((args.runs_dir / 'timeline_complete.json').read_text())
    assert complete['status'] == 'complete' and complete['no_NCU'] and complete['configured_clock_power_unchanged']
    assert complete['exclusive_clock_window_confirmed']
    rows = json.loads((args.runs_dir / 'timeline_runs.json').read_text())
    assert len(rows) == complete['runs'] == 19
    traces = [summarize(row) for row in rows if row['stamps'] and row['complete_window']]
    perf = [row for row in rows if row['kind'] == 'performance']
    assert len(perf) == 8
    perturb = []
    for probe in ('probe_w1_tile128', 'probe_w1_tile1024'):
        selected = [row for row in perf if row['comparison'] == probe]
        assert [row['arm'] for row in selected] == ['disabled', probe, probe, 'disabled']
        assert all(row['digests'] == selected[0]['digests'] for row in selected)
        native = [v for row in selected if row['arm'] == 'disabled' for v in row['ms']]
        instrumented = [v for row in selected if row['arm'] == probe for v in row['ms']]
        assert len(native) == len(instrumented) == 20
        perturb.append(dict(q=170100, arm=probe, native_best_ms=min(native), probe_best_ms=min(instrumented),
                            best_latency_overhead_pct=100*(min(instrumented)/min(native)-1),
                            native_median_ms=statistics.median(native), probe_median_ms=statistics.median(instrumented),
                            median_latency_overhead_pct=100*(statistics.median(instrumented)/statistics.median(native)-1),
                            scope='Window-specific adjacent ABBA; no pooling baseline runs across windows',
                            formal_estimate=bool(args.clock_telemetry_reviewed)))
    telemetry = clocks_for(perf, args.runs_dir)
    assert not any(x.get('telemetry_missing') for x in telemetry)
    early = json.loads(args.early_summary.read_text()) if args.early_summary.exists() else None
    out = args.out_dir.resolve(); out.mkdir(parents=True)
    plots = []
    for result in perturb:
        row = next(x for x in perf if x['arm'] == result['arm'] and x['position'] == 1)
        plots.append(plot(row, result, out, args.clock_telemetry_reviewed))
    result = dict(status='VALID_OUTPUT_INSTRUMENTED_OBSERVATIONS_ONLY' if args.clock_telemetry_reviewed else 'CAPTURE_COMPLETE_CLOCK_REVIEW_PENDING',
                  clock_window_note=complete['clock_window_note'], clock_telemetry_reviewed=args.clock_telemetry_reviewed,
                  interpretation_limit='No native component cost or asynchronous execution duration follows from these intervals.',
                  golden_scope='q129/8193 all arms; q18433 baseline/tile128 activates 128-143; tile1024 at q170100 uses identical native O/LSE digests, not separate full golden.',
                  perturbation=perturb, traces=traces, clock_telemetry=telemetry, plots=plots,
                  early_window_context=dict(first_tile=8, count=16, separate_run=True,
                      prior_summary_path=str(args.early_summary), prior_perturbation=early.get('perturbation') if early else None,
                      limitation='Early-window correction rate is not the sequence-wide rate; early and late traces are independent runs.'),
                  quantization='GCD of observed positive timestamp differences is a sample-grid diagnostic, not a full globaltimer calibration; zero spans are unresolved.')
    (out / 'timeline_late_summary.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(dict(status=result['status'], perturbation=perturb, traces=len(traces)), indent=2))


if __name__ == '__main__':
    main()
