"""CPU-only analysis of complete combination timelines; no overwrite by default.

Per-role percentages describe disjoint observed program intervals within that
role's own sampled cycles. Different roles overlap: these are NOT whole-kernel
cost shares. Tensor Core activity belongs to the separate ordinary-counter run.
"""
import argparse
import json
from pathlib import Path
import statistics

from analyze_timeline_late import summarize, clocks_for
from run_combo_timeline import PARENTS, POLICIES

P = Path(__file__).resolve().parent
ROLES = [(0,14,'Peer 0 loader'),(1,14,'Peer 1 loader'),(0,0,'Leader QK control'),(0,1,'Leader PV control'),
         (0,2,'Peer 0 G0'),(0,6,'Peer 0 G1'),(1,2,'Peer 1 G0'),(1,6,'Peer 1 G1'),
         (0,10,'Peer 0 correction'),(1,10,'Peer 1 correction')]
SPANS = {
    0:[(0,1,'K_wait','wait'),(2,3,'QK_submit_program_span','program')],
    1:[(0,1,'O_slot_wait','wait'),(2,3,'P_slot_wait','wait'),(8,9,'V_wait','wait'),(5,7,'PV_submit_program_span','program')],
    2:[(0,1,'S_wait','wait'),(1,2,'load_or_group_barrier_program_span','program'),
       (2,5,'score_or_constant_P_program_span','program'),(5,7,'P_publish_program_span','program'),
       (7,8,'post_P_release_program_span','program'),(8,9,'chain_and_C_acquire_program_span','program')],
    10:[(0,1,'stats_wait','wait'),(4,5,'O_wait','wait'),(6,7,'rescale_body_program_span','program')],
    14:[(0,1,'K_slot_wait','wait'),(2,3,'K_TMA_issue_program_span','program'),
        (4,5,'V_slot_wait','wait'),(6,7,'V_TMA_issue_program_span','program')],
}
SPANS[6] = SPANS[2]


def per_role_duty(row):
    """Clip all named spans to 15 complete observed tile-start periods.

Some V hooks use the same tile number but precede its O acquisition. Clipping
by timestamps, rather than assuming numeric slot order, handles this correctly.
"""
    s = {tuple(x[:4]):x[4] for x in row['stamps']}
    first, count = row['sampling']['first_tile'], row['sampling']['tile_count']
    results = []
    for peer, role, label in ROLES:
        lo, hi = s[peer,role,first,0], s[peer,role,first+count-1,0]
        assert hi > lo, (row['key'], peer, role, 'Nonpositive observation window')
        intervals = []
        totals = {name:0 for _,_,name,_ in SPANS[role]}
        groups = dict(wait=0, program=0)
        unresolved = 0
        for tile in range(first, first+count):
            for start, end, name, group in SPANS[role]:
                a, b = s.get((peer,role,tile,start)), s.get((peer,role,tile,end))
                if a is None or b is None: continue
                assert b >= a
                unresolved += int(a == b)
                a, b = max(a,lo), min(b,hi)
                if b > a: intervals.append((a,b,name,group))
        intervals.sort()
        last = lo
        for a,b,name,group in intervals:
            assert a >= last, (row['key'],peer,role,'Overlapping same-role categories cannot be summed',a,last,name)
            totals[name] += b-a; groups[group] += b-a; last=b
        width = hi-lo
        groups['uncovered'] = width-sum(groups.values())
        assert groups['uncovered'] >= 0
        periods = [s[peer,role,t+1,0]-s[peer,role,t,0] for t in range(first,first+count-1)]
        results.append(dict(peer=peer,role=role,label=label,observed_window_ns=width,
            periods=count-1,median_tile_start_period_ns=statistics.median(periods),
            group_ns=groups,group_pct={k:100*v/width for k,v in groups.items()},
            phase_ns=totals,phase_pct={k:100*v/width for k,v in totals.items()},
            zero_ns_unresolved_intervals=unresolved,
            denominator='This role: first sampled tile slot0 to last sampled tile slot0, excluding the final partial cycle',
            limitation='Wait means explicitly bracketed wait hooks only. Other program spans can contain mixed waits, scheduling and reordered arithmetic; they are not compute-only. Across-role percentages are not additive and are not device utilization.'))
    return results


def perturbation(perf):
    result = []
    for parent in PARENTS:
        for policy in POLICIES:
            for window in ('early','late'):
                key=parent+'_'+policy+'_'+window
                rows=[x for x in perf if x['comparison']==key]
                assert len(rows)==4 and [x['position'] for x in rows]==[0,1,2,3]
                assert [x['view'] for x in rows]==['off',window,window,'off']
                assert all(x['digests']==rows[0]['digests'] for x in rows)
                values={v:[t for x in rows if x['view']==v for t in x['ms']] for v in ('off',window)}
                off,on=values['off'],values[window]
                assert len(off)==len(on)==20
                result.append(dict(comparison=key,parent_arm=parent,policy=policy,window=window,
                    off_best_ms=min(off),probe_best_ms=min(on),off_median_ms=statistics.median(off),probe_median_ms=statistics.median(on),
                    best_latency_overhead_pct=100*(min(on)/min(off)-1),
                    median_latency_overhead_pct=100*(statistics.median(on)/statistics.median(off)-1),
                    scope='Own adjacent ABBA only; no cross-window or cross-combination baseline pooling'))
    return result


def plot_timeline(row, estimate, out, reviewed, note_override=None):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch
    s={tuple(x[:4]):x[4] for x in row['stamps']}; origin=min(s.values())
    first,count=row['sampling']['first_tile'],row['sampling']['tile_count']
    colors=dict(wait='#a5adb9',submit='#397bbf',path='#159c94',tail='#9e70b1',rescale='#e1933b')
    fig,ax=plt.subplots(figsize=(16,7.2))
    for y,(peer,role,label) in enumerate(ROLES):
        if role==14: spans=[(0,1,'wait'),(2,3,'submit'),(4,5,'wait'),(6,7,'submit')]
        elif role==0: spans=[(0,1,'wait'),(2,3,'submit')]
        elif role==1: spans=[(0,1,'wait'),(2,3,'wait'),(8,9,'wait'),(5,7,'submit')]
        elif role in (2,6): spans=[(0,1,'wait'),(1,7,'path'),(7,9,'tail')]
        else: spans=[(0,1,'wait'),(4,5,'wait'),(6,7,'rescale')]
        for tile in range(first,first+count):
            labelled=False
            for a,b,group in spans:
                if (peer,role,tile,a) not in s or (peer,role,tile,b) not in s: continue
                a,b=s[peer,role,tile,a],s[peer,role,tile,b]
                assert b>=a
                if a==b: continue
                ax.broken_barh([((a-origin)/1000,(b-a)/1000)],(y-.32,.64),facecolors=colors[group],edgecolor='white',linewidth=.3)
                if group!='wait' and not labelled:
                    ax.text((a-origin)/1000,y-.35,str(tile),fontsize=6,color='#444'); labelled=True
    mode='Native softmax' if row['parent_arm']=='native_publication_control' else 'One-add / constant-P path'
    note=f"Own off/on best latency change: {estimate['best_latency_overhead_pct']:+.2f}%" if reviewed else 'Clock telemetry review pending'
    if note_override is not None: note=note_override
    ax.set_title(f"{mode}; O body {row['policy']}; tiles {first}-{first+count-1}; S={row['q']}\n{note}. Blue spans are submission, NOT asynchronous MMA execution.",loc='left',fontsize=11,pad=14)
    ax.set_yticks(range(len(ROLES)),[x[2] for x in ROLES]); ax.invert_yaxis()
    ax.set_xlabel('Observed globaltimer time from first sample (microseconds)'); ax.grid(axis='x',alpha=.2); ax.set_axisbelow(True)
    path_label='Score/softmax/P publication program span' if row['parent_arm']=='native_publication_control' else 'Constant-P publication program span (not exp)'
    ax.legend(handles=[Patch(color=colors[k],label=l) for k,l in [('wait','Observed wait / scheduling'),('submit','Submit-side program span'),('path',path_label),('tail','Post-release / chain / C acquire'),('rescale','Executed O rescale body')]],
        loc='upper center',bbox_to_anchor=(.5,-.12),ncol=3,frameon=False,fontsize=8)
    smids={peer:sorted({x[2] for x in row['smids'] if x[0]==peer}) for peer in (0,1)}
    caption=f'Head/batch 0, one CTA pair, one warp/lane per role; physical SM IDs {smids}. Last launch only; separate runs for each window/combination.\nInstrumented scheduling is not native component cost. Roles overlap. Zero-ns intervals are unresolved. No NCU or exp-only duration.'
    fig.text(.01,-.025,caption,fontsize=8,va='top'); fig.tight_layout()
    paths=[]
    for suffix in ('png','svg'):
        path=out/(row['comparison']+'.'+suffix); fig.savefig(path,dpi=180,bbox_inches='tight'); paths.append(path.name)
    plt.close(fig)
    return dict(comparison=row['comparison'],key=row['key'],files=paths,caption=caption)


def plot_duty(selected, out, window):
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(2,2,figsize=(15,10),sharex=True)
    for ax,(row,duties) in zip(axes.flat,selected):
        left=[0.0]*len(duties)
        for group,color in [('wait','#a5adb9'),('program','#159c94'),('uncovered','#e7e9ed')]:
            values=[x['group_pct'][group] for x in duties]
            legend = {'wait':'Explicit wait hooks','program':'Other observed spans (may wait)','uncovered':'Uncovered'}
            ax.barh(range(len(duties)),values,left=left,color=color,label=legend[group])
            left=[a+b for a,b in zip(left,values)]
        ax.set_yticks(range(len(duties)),[x['label'] for x in duties]);ax.invert_yaxis();ax.set_xlim(0,100)
        mode='Native softmax' if row['parent_arm']=='native_publication_control' else 'One-add / constant P'
        ax.set_title(f"{mode}; O body {row['policy']}");ax.set_xlabel("% of each sampled role's own 15-cycle window")
    axes[0,0].legend(frameon=False,fontsize=8)
    fig.suptitle(f'{window} window: observed per-role interval coverage\nNot whole-kernel cost shares, not TC utilization; roles execute concurrently',fontsize=12)
    fig.tight_layout()
    for suffix in ('png','svg'):fig.savefig(out/f'role_duty_{window}.{suffix}',dpi=180,bbox_inches='tight')
    plt.close(fig)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--runs-dir',type=Path,default=P/'combo_timeline_runs')
    ap.add_argument('--out-dir',type=Path,default=P/'combo_timeline_analysis')
    ap.add_argument('--write',action='store_true')
    ap.add_argument('--clock-telemetry-reviewed',action='store_true')
    args=ap.parse_args()
    if not args.write:
        print(json.dumps(dict(status='PLAN_ONLY_CPU',four_combinations=True,windows=['early','late'],
            independent_off_on_perturbation=True,percentages='Per-role observed cycles, not whole-kernel shares',
            submits_not_MMA_execution=True,requires_complete_smoke_perf=True),indent=2));return
    assert not args.out_dir.exists()
    assert not any((args.runs_dir/(x+'.stopped.json')).exists() for x in ('smoke','perf'))
    gates={phase:json.loads((args.runs_dir/(phase+'.complete.json')).read_text()) for phase in ('smoke','perf')}
    for phase,gate in gates.items():
        assert gate['status']=='PASS' and gate['no_NCU'] and gate['no_SourceCounters'] and gate['configured_clock_power_unchanged'] and gate['exclusive_clock_window_confirmed']
        assert len(gate['results'])==(28 if phase=='smoke' else 32)
    for field in ('manifest_sha256','binary_sha256','matrix_gate_sha256'):
        assert gates['smoke'][field]==gates['perf'][field]
    perf=gates['perf']['results']; estimates=perturbation(perf)
    telemetry=clocks_for(perf,args.runs_dir)
    assert not any(x.get('telemetry_missing') for x in telemetry)
    traces=[];chosen=[]
    for row in perf:
        if row['view']=='off':continue
        assert row['complete_window']
        assert all(x[3]==int(row['policy']=='execute') for x in row['correction_flags'])
        summary=summarize(row)
        if row['parent_arm']=='softmax_oneadd':
            aliases={'score_load_and_group_barrier':'group_barrier_without_score_load',
                     'score_ready_to_P_release':'constant_P_path_to_release',
                     'tail_chain_C_wait':'post_release_and_C_acquire_program_span'}
            for phase in summary['phases']:
                phase['phase']=aliases.get(phase['phase'],phase['phase'])
        summary['parent_arm']=row['parent_arm'];summary['policy']=row['policy'];summary['comparison']=row['comparison']
        summary['per_role_interval_coverage']=per_role_duty(row)
        summary['phase_label_limit']='Score-ready and tail labels denote program boundaries, not isolated exp or add latency.'
        traces.append(summary)
        if row['position']==1:chosen.append((row,summary['per_role_interval_coverage']))
    assert len(traces)==16 and len(chosen)==8
    out=args.out_dir.resolve();out.mkdir(parents=True)
    plots=[plot_timeline(row,next(x for x in estimates if x['comparison']==row['comparison']),out,args.clock_telemetry_reviewed) for row,_ in chosen]
    for window in ('early','late'):plot_duty([(r,d) for r,d in chosen if r['window']==window],out,window)
    report=dict(status='VALID_INSTRUMENTED_OBSERVATIONS_ONLY' if args.clock_telemetry_reviewed else 'CLOCK_REVIEW_PENDING',
        clock_telemetry_reviewed=args.clock_telemetry_reviewed,perturbation=estimates,traces=traces,plots=plots,clock_telemetry=telemetry,
        interpretation='No native component costs or asynchronous MMA execution times follow from these sampled intervals; per-role percentages must not be summed across roles.',
        TC_activity_source='Separate run_combo_counters.py ordinary hardware counters, never timeline blue bars',
        golden_scope='q129 inactive; q8193 early active; q18433 late active. Native/execute requires FA golden; destructive probes finite and digest-identical to own timer-off controls; oneadd inherits independent uniform-P oracle via exact code/output gates.',
        large_shape_scope='q170100 probe/off digest equivalence, not independent full golden; one sampled CTA pair and last launch only')
    write=lambda path,data:path.write_text(json.dumps(data,indent=2)+'\n')
    write(out/'combo_timeline_summary.json',report)
    lines=['# Combination timeline: observed intervals','',
        'These percentages use each role\'s own 15-cycle sample window. Roles overlap; do not add rows or interpret them as whole-kernel cost shares.','',
        '| Combination/window | Role | Median tile-start period ns | Explicit wait hooks % | Other observed spans (may wait) % | Uncovered % |',
        '|---|---|---:|---:|---:|---:|']
    for row,duties in chosen:
        for d in duties:
            g=d['group_pct'];lines.append(f"| {row['comparison']} | {d['label']} | {d['median_tile_start_period_ns']:.1f} | {g['wait']:.2f} | {g['program']:.2f} | {g['uncovered']:.2f} |")
    (out/'observed_role_coverage.md').write_text('\n'.join(lines)+'\n')
    print(json.dumps(dict(status=report['status'],traces=len(traces),plots=len(plots)),indent=2))


if __name__=='__main__':main()
