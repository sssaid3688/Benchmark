"""CPU-only incremental figures from independent combo/window short batches.

Plots completed smoke traces immediately. Optional measured off/probe AB pairs
are labelled gap observations, never strict ABBA or clean best performance.
"""
import argparse
import json
from pathlib import Path
import statistics

from analyze_combo_timeline import per_role_duty, plot_duty, plot_timeline
from run_combo_timeline import PARENTS, POLICIES, diagnostics, parse_output, sha, write_json
from run_combo_timeline_opportunistic import assess, check_smoke


def load_case(path):
    if path.is_dir():
        # A completed smoke remains usable if a subsequent performance launch
        # encounters a busy GPU. Never label partial performance a full pair.
        candidates=[path/'batch.complete.json',path/'smoke.complete.json']
        path=next((x for x in candidates if x.exists()),None)
        assert path is not None, 'No completed short batch or smoke gate'
    data=json.loads(path.read_text())
    assert data['status']=='SHORT_BATCH_RECORDED' and data['plan']['mode']=='opportunistic'
    assert data['no_NCU'] and data['no_SourceCounters'] and not data['strict_complete']
    parent,policy,window=(data['plan'][x] for x in ('parent_arm','policy','window'))
    smoke=[r for r in data['results'] if r['kind']=='smoke']
    if not smoke:smoke=data['smoke_gate']['results']
    check_smoke(smoke,parent,policy,window)
    for row in data['results']:
        log=(path.parent/row['key']).with_suffix('.log').read_text()
        parsed=parse_output(log,dict(parent_arm=parent,policy=policy,view=row['view'],
            first_tile=128 if row['view']=='late' else 8,tile_count=16),row['q'])
        assert all(row[k]==v for k,v in parsed.items()), 'Saved trace differs from original log'
        if row['kind']=='smoke':
            info=diagnostics(log,parent==PARENTS[0] and policy=='execute')
            assert all(row[k]==v for k,v in info.items()), 'Saved correctness fields differ from diagnostic log'
        prefix=path.parent/row['key']
        samples=[json.loads(x) for x in prefix.with_suffix('.telemetry.jsonl').read_text().splitlines()]
        preflight=json.loads(prefix.with_suffix('.settling.json').read_text())['samples']
        assert json.dumps(assess(samples,preflight),sort_keys=True)==json.dumps(row['assessment'],sort_keys=True)
    perf=[r for r in data['results'] if r['kind']=='performance']
    estimate=None
    if perf:
        assert len(perf)==2 and [r['view'] for r in perf]==['off',window]
        assert perf[0]['digests']==perf[1]['digests']
        assert all(r['warmup']==r['iterations']==10 and len(r['ms'])==10 for r in perf)
        comparable=(all(r['assessment']['observed_gap_timing_eligible'] for r in perf)
            and perf[0]['assessment']['configured_clock_power']==perf[1]['assessment']['configured_clock_power'])
        if comparable:
            estimate=dict(observed_off_min_ms=min(perf[0]['ms']),observed_probe_min_ms=min(perf[1]['ms']),
                observed_min_change_pct=100*(min(perf[1]['ms'])/min(perf[0]['ms'])-1),
                observed_median_change_pct=100*(statistics.median(perf[1]['ms'])/statistics.median(perf[0]['ms'])-1),
                clean_performance_claim=False,ABBA=False,
                interpretation='One adjacent off/probe AB pair; no observed whole-process contamination, but host sampling does not prove exclusivity or identical effective clocks. Not a causal probe overhead or a clean best.')
        row=perf[1]
        note=(f"Observed AB minimum change {estimate['observed_min_change_pct']:+.2f}%; sampled gap only, not clean best"
              if estimate else 'Gap capture: interference/coverage/configuration gate failed; no qualified performance comparison')
    else:
        row=next(r for r in smoke if r['view']==window and r['complete_window'])
        note='Completed correctness run; timeline only, performance and instrumentation overhead not established'
    row=dict(row,comparison=parent+'_'+policy+'_'+window)
    assert row['complete_window'] and all(x[3]==int(policy=='execute') for x in row['correction_flags'])
    return dict(path=str(path.resolve()),sha256=sha(path.read_bytes()),data=data,row=row,note=note,estimate=estimate,
                duties=per_role_duty(row),has_performance=bool(perf))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--inputs',nargs='+',type=Path,required=True)
    ap.add_argument('--out-dir',type=Path,required=True)
    ap.add_argument('--write',action='store_true')
    args=ap.parse_args()
    if not args.write:
        print(json.dumps(dict(status='PLAN_ONLY_CPU',inputs=[str(x) for x in args.inputs],
            incremental=True,smoke_only_plots=True,no_clean_best=True,no_MMA_execution_inference=True),indent=2));return
    assert not args.out_dir.exists(), 'Use a new analysis directory'
    cases=[load_case(p) for p in args.inputs]
    assert len({c['data']['gates']['policy_manifest_sha256'] for c in cases})==1
    chosen={}
    uniform={}
    for case in cases:
        row=case['row'];key=row['comparison']
        if key in chosen:
            assert chosen[key]['has_performance']!=case['has_performance'], 'Select one exact run per combo/window; never silently pick fastest'
            if not case['has_performance']:continue
        chosen[key]=case
        for r in case['data']['results']:
            if r['parent_arm']=='softmax_oneadd':
                if r['q'] in uniform:assert uniform[r['q']]==r['digests'], 'Oneadd result differs across O policies/windows'
                else:uniform[r['q']]=r['digests']
    out=args.out_dir.resolve();out.mkdir(parents=True)
    plots=[]
    for key,case in chosen.items():
        plot=plot_timeline(case['row'],{},out,False,note_override=case['note'])
        plot.update(input=case['path'],input_sha256=case['sha256'],
            observed_AB_pair=case['estimate'],per_role_interval_coverage=case['duties'])
        plots.append(plot)
    for window in ('early','late'):
        keys=[p+'_'+s+'_'+window for p in PARENTS for s in POLICIES]
        if all(k in chosen for k in keys):
            plot_duty([(chosen[k]['row'],chosen[k]['duties']) for k in keys],out,window)
    expected={p+'_'+s+'_'+w for p in PARENTS for s in POLICIES for w in ('early','late')}
    report=dict(status='INCREMENTAL_GAP_OBSERVATIONS',plots=plots,missing_combinations=sorted(expected-set(chosen)),
        clean_best_performance=False,strict_ABBA_complete=False,
        interpretation='Program intervals and per-role sampled-cycle coverage only. Oneadd is constant-P path, not exp. Blue bars are submission, not asynchronous MMA execution. Roles overlap; percentages cannot be added into whole-kernel cost or used as Tensor Core activity.',
        performance='Any contaminated or incompletely monitored case is excluded from gap AB comparison. No gap result is certified clean best. Raw main-kernel durations remain in source records.',
        counters='Tensor Core activity requires separate uninstrumented ordinary NCU counters; NCU must never profile these globaltimer kernels.')
    write_json(out/'combo_timeline_gap_summary.json',report)
    lines=['# Independent gap timeline observations','',report['interpretation'],'',report['performance'],'',
        '| Combination | Q | Role | Median tile-start period ns | Explicit wait % | Other observed spans % | Uncovered % |',
        '|---|---:|---|---:|---:|---:|---:|']
    for case in chosen.values():
        for duty in case['duties']:
            g=duty['group_pct']
            lines.append(f"| {case['row']['comparison']} | {case['row']['q']} | {duty['label']} | {duty['median_tile_start_period_ns']:.1f} | {g['wait']:.2f} | {g['program']:.2f} | {g['uncovered']:.2f} |")
    (out/'observed_role_coverage.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps(dict(status=report['status'],plots=len(plots),missing=report['missing_combinations']),indent=2))


if __name__=='__main__':main()
