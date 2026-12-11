"""Read verified raw evidence; distinguish last-launch probes from timing minima."""
import json
import statistics as st
from run_worker import HERE,ARMS,sha,save

def main():
    suite=json.loads((HERE/'perf_suite.json').read_text())
    assert suite['status']=='ALL_32_CAPTURES_COMPLETE_REVIEW_OBSERVATIONS'
    reviews=json.loads((HERE/'observation_review.json').read_text())
    reviews={r['directory']:r for r in reviews['rows']}
    groups={}
    for record in suite['rows']:
        d=HERE/record['directory'];r=json.loads((d/'result.json').read_text())
        assert sha(d/'result.json')==record['result_sha256']==reviews[d.name]['result_sha256']
        assert sha(d/'worker/result.json')==record['worker_sha256']==r['worker_sha256']
        assert sha(d/'binary_audit.json')==record['audit_sha256']
        assert reviews[d.name]['admitted'], ('UNADMITTED',d.name,reviews[d.name])
        worker=json.loads((d/'worker/result.json').read_text());audit=json.loads((d/'binary_audit.json').read_text())
        assert worker['status']=='PASS' and worker['post_capture_same'] and worker['finite']
        assert audit['status']=='PASS_PARENT_TEXT_PROTECTED_COUNTS_AND_TIMER_SITES'
        q,arm,variant=r['sequence'],r['arm'],r['variant'];key=(q,arm)
        g=groups.setdefault(key,dict(sequence=q,shape=[1,40,q,128],arm=arm,native_FA_math=arm.startswith('native'),jobs=[],probes=[]))
        g['jobs'].append(dict(directory=d.name,variant=variant,samples_ms=r['samples_ms'],review=reviews[d.name],
                              worker_sha256=sha(d/'worker/result.json'),audit=audit))
        if variant=='probe':
            probe=json.loads((d/'worker/probe.json').read_text());assert probe['capture_expected'] and worker['off_on_bitwise_equal']
            capture=dict(directory=d.name,probe_sha256=sha(d/'worker/probe.json'),last_launch_ms=r['samples_ms'][1],
                         source_launch_index=1,windows=[])
            for w in range(2):
                values=[probe['probe'][(w*8+i)*6:(w*8+i+1)*6] for i in range(8)]
                assert all(row==sorted(row) and min(row)>0 for row in values)
                spans=[]
                for i in range(7):
                    row=values[i];following=values[i+1]
                    delta=[row[k+1]-row[k] for k in range(5)]+[following[0]-row[-1]]
                    assert min(delta)>=0 and sum(delta)==following[0]-row[0]
                    spans.append(delta)
                means=[st.mean(v[k] for v in spans) for k in range(6)]
                medians=[st.median(v[k] for v in spans) for k in range(6)]
                capture['windows'].append(dict(window='early' if w==0 else 'late',j_range=probe['windows'][w],
                        timestamps_ns=values,seven_complete_step_spans_ns=spans,mean_spans_ns=means,median_spans_ns=medians,
                        mean_full_step_ns=sum(means),mean_AF_ns=sum(means[:5])))
            g['probes'].append(capture)
    assert set(groups)=={(q,a) for q in (170100,510300) for a in ARMS}
    for g in groups.values():
        assert len(g['jobs'])==4 and [j['variant'] for j in g['jobs']]==['off','probe','probe','off']
        g['off_samples_ms']=[v for j in g['jobs'] if j['variant']=='off' for v in j['samples_ms']]
        g['on_samples_ms']=[v for j in g['jobs'] if j['variant']=='probe' for v in j['samples_ms']]
        g['off_best_ms']=min(g['off_samples_ms']);g['on_best_ms']=min(g['on_samples_ms'])
        g['min_latency_probe_change_percent']=100*(g['on_best_ms']/g['off_best_ms']-1)
        g['mean_windows']={w:dict(mean_spans_ns=[st.mean(p['windows'][idx]['mean_spans_ns'][k] for p in g['probes']) for k in range(6)],
                                mean_full_step_ns=st.mean(p['windows'][idx]['mean_full_step_ns'] for p in g['probes']))
                           for idx,w in enumerate(('early','late'))}
    comparisons=[]
    for q in (170100,510300):
        for kind in ('native','diagnostic'):
            c,t=groups[(q,kind+'_control')],groups[(q,kind+'_defer_qk0_wait')]
            comparisons.append(dict(sequence=q,kind=kind,windows={w:dict(
                control_ns=c['mean_windows'][w],shift_ns=t['mean_windows'][w],
                delta_spans_ns=[y-x for x,y in zip(c['mean_windows'][w]['mean_spans_ns'],t['mean_windows'][w]['mean_spans_ns'])],
                full_step_delta_ns=t['mean_windows'][w]['mean_full_step_ns']-c['mean_windows'][w]['mean_full_step_ns']) for w in ('early','late')}))
    result=dict(status='PASS_BOTH_SHAPES_ALL_FOUR_PARENTS_MATCHED_PROBE_EVIDENCE',groups=list(groups.values()),comparisons=comparisons,
                semantics=dict(intervals=['A_B: original QK0 wait and control','B_C: P1/O1 ready wait','C_D: PV1 submission and optional deferred QK0 wait',
                                          'D_E: p0 named wait and preparation','E_F: QK1 preparation/submission/completion wait','F_nextA: remaining PV0/QK0 side'],
                               selection='CTA0, first m0/head0/batch0 work tile, tid384; each window uses seven adjacent complete steps from eight recorded steps',
                               averaging='Two separate on captures, last launch of each only; 14 adjacent steps per window. Not independent global samples.',
                               probe_timing='globaltimer ns, program spans not async MMA execution durations; timings need not equal NSYS best launch',
                               observation='Observed activity gaps, not proof of exclusive GPU ownership; no clocks/power/external-process changes'),
                provenance=dict(suite_sha256=sha(HERE/'perf_suite.json'),review_sha256=sha(HERE/'observation_review.json'),summarizer_sha256=sha(__file__)))
    save(HERE/'SUMMARY.json',result)
    print(json.dumps([dict(sequence=g['sequence'],arm=g['arm'],off_best_ms=g['off_best_ms'],on_best_ms=g['on_best_ms'],perturbation=g['min_latency_probe_change_percent']) for g in groups.values()],indent=2))

if __name__=='__main__':main()
