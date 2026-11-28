"""Summarize observed trace contrasts without turning them into FA cycle constants."""
from pathlib import Path
from collections import Counter
import hashlib,json
p=Path(__file__).resolve().parent;f=p/'scheduler_trace_with_nop_result_audit.json';a=json.loads(f.read_text())
assert a['status']=='PASS' and a['ordinary_launches']==6240
rows=a['configurations_with_traces'];groups=[]
for family in ['scheduler_clock_yield','scheduler_nop_yield']:
    part=[r for r in rows if r['prefix'].startswith(family)]
    for sweep in [0,1]:
        for mask in sorted({r['mask'] for r in part}):
            r=[x for x in part if x['sweep']==sweep and x['mask']==mask];assert len(r)==4
            arms={}
            for arm in ['baseline','variant']:
                selected=[x for x in r if x['prefix'].endswith(arm)];assert len(selected)==2
                samples=[s for x in selected for s in x['samples']];assert len(samples)==20
                spans=[s['whole_observed_span'] for s in samples]
                overlap=Counter(s['peak_overlapping_trace_spans'] for s in samples)
                vectors=[sum(sorted(s['relative_clocks'].values()),[]) for s in samples]
                arms[arm]=dict(observed_span_range=[min(spans),max(spans)],peak_overlap_histogram=dict(sorted(overlap.items())),
                               canonical_trace_vectors=vectors)
            aa=arms['baseline'];bb=arms['variant']
            distances=[max(abs(x-y) for x,y in zip(av,bv)) for av in aa['canonical_trace_vectors'] for bv in bb['canonical_trace_vectors']]
            within=[]
            for arm in arms.values():
                vs=arm['canonical_trace_vectors'];within.append(max(max(abs(x-y) for x,y in zip(vs[0],v)) for v in vs))
                del arm['canonical_trace_vectors']
            groups.append(dict(family=family,sweep=sweep,mask=mask,arms=arms,
                               cross_arm_canonical_trace_max_deviation_range=[min(distances),max(distances)],
                               within_arm_deviation_from_first=within,
                               interpretation='Canonical row ordering ignores identical-warps permutation. Deviations are observed clock-timestamp differences, not instruction latency.'))
result=dict(status='AUDITED DIAGNOSTIC; no complete B300 scheduling policy accepted',
            full_audit_sha256=hashlib.sha256(f.read_bytes()).hexdigest(),configurations=312,launches=6240,
            single_warp_primary_spacing_checks=a['single_warp_checks'],contrasts=groups,
            conclusions=[
              'The stall4 clock yield comparison changes multiwarp progress despite redundant next-cycle exclusion and no arithmetic source-register reads.',
              'The same stall4 yield-bit comparison on NOP does not reproduce the large clock effect; small residual differences remain and are reported.',
              'Opcode-independent persistent-priority claims are not justified. Clock/front-end/write-allocation specific behavior remains possible.',
              'Neither a fixed extra cost per yield nor a native-FA scheduler model is accepted.'],
            whole_FA_time_used=False,FA_theoretical_parameters_changed=False,
            prospective_next='Use identical clock controls while changing a non-clock, register-producing instruction; distinguish clock-specific from general result/dispatch behavior before modeling FA.',
            references=[dict(url='https://arxiv.org/html/2503.20481v1#S5.SS1',use='Prior-architecture methodology and candidate hypotheses only; not B300 constants'),
                        dict(url='https://docs.nvidia.com/nsight-compute/ProfilingGuide/',use='Diagnostic warp-state interpretation; no new profiling performed')])
(p/'scheduler_control_summary.json').write_text(json.dumps(result,indent=2)+'\n')
for r in groups:
    if r['sweep']==0 and r['mask'] in [1,17,3,4369]:print(json.dumps(r))
