"""Independently inspect all full outputs and all launch digests, including warmups."""
from pathlib import Path
from collections import Counter
import hashlib,json,struct,sys
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
BYTE_COUNT=512*272;U64MASK=(1<<64)-1
def fnv(data):
    h=14695981039346656037
    for b in data:h=((h^b)*1099511628211)&U64MASK
    return h
def trace_overlap(clocks):
    events=[]
    for ts in clocks.values():events.extend([(ts[0],1),(ts[-1],-1)])
    live=0;peak=0
    for _,change in sorted(events):live+=change;peak=max(peak,live)
    return peak
all_runs=[];summary=[];files={};telemetry=[];total_launches=0
with_nop='--with-nop' in sys.argv
manifests=['scheduler_clock_trace_runs.json','scheduler_clock_yield_runs.json']
if with_nop:manifests.append('scheduler_nop_yield_runs.json')
for manifest in manifests:
    runs=json.loads((p/manifest).read_text());assert len(runs)==4
    for run in runs:
        driver=p/'scheduler_clock_trace_driver';assert sha(driver.read_bytes())==run['driver_sha256']
        binary=p/f'scheduler_clock_trace_{run["mode"]}.cubin';assert sha(binary.read_bytes())==run['cubin_sha256']
        monitor=p/(run['prefix']+'.telemetry.jsonl');states=[json.loads(x) for x in monitor.read_text().splitlines()]
        assert states and not any(x['foreign'] for x in states);telemetry.append(dict(file=monitor.name,sha256=sha(monitor.read_bytes()),samples=len(states)))
        assert len(run['configs'])==26
        for c in run['configs']:
            original=Path(c['file']);f=p/original.parent.name/original.name;data=f.read_bytes();assert len(data)==20*BYTE_COUNT
            files[str(f.relative_to(p))]=sha(data);mask=c['mask'];ws=[w for w in range(16) if mask&(1<<w)];samples=[]
            histogram=Counter();peaks=[];spans=[];ids_seen=[]
            for rep in range(20):
                block=memoryview(data)[rep*BYTE_COUNT:(rep+1)*BYTE_COUNT];assert fnv(block)==c['digests'][rep]
                warps=[];clocks={};sm0=None
                for t in range(512):
                    at=t*272;wid,sm,active,tid=struct.unpack_from('<4I',block,at)
                    assert tid==t and active==mask&(1<<(t//32))
                    if sm0 is None:sm0=sm
                    assert sm==sm0
                    if t%32==0:
                        warps.append(wid);ts=struct.unpack_from('<32Q',block,at+16)
                        if active:
                            assert all(b>a>0 for a,b in zip(ts,ts[1:]));clocks[t//32]=ts
                        else:assert ts==(0,)*32
                    else:
                        assert wid==warps[t//32]
                        first=(t//32*32)*272
                        assert block[at+16:at+272]==block[first+16:first+272]
                assert len(set(warps))==16 and all(warps[w]%4==warps[w%4]%4 for w in range(16))
                total_launches+=1
                if rep>=10:
                    anchor=min(ts[0] for ts in clocks.values());relative={w:[v-anchor for v in ts] for w,ts in clocks.items()}
                    peak=trace_overlap(clocks);span=max(ts[-1] for ts in clocks.values())-anchor
                    peaks.append(peak);spans.append(span);ids_seen.append(warps)
                    for ts in clocks.values():histogram.update(b-a for a,b in zip(ts,ts[1:]))
                    samples.append(dict(rep=rep,smid=sm0,physical_warp_ids=warps,relative_clocks=relative,
                                        peak_overlapping_trace_spans=peak,whole_observed_span=span))
            row=dict(manifest=manifest,prefix=run['prefix'],mode=run['mode'],sweep=c['sweep'],mask=mask,
                     active_logical_warps=ws,file=str(f.relative_to(p)),file_sha256=files[str(f.relative_to(p))],
                     full20_launch_outputs_checked=True,delta_histogram=dict(sorted(histogram.items())),
                     peak_overlap_histogram=dict(sorted(Counter(peaks).items())),observed_spans=spans,samples=samples)
            summary.append(row)
        print('INDEPENDENT_CLOCK_AUDIT_RUN_PASS',run['prefix'],flush=True)
        all_runs.append({k:v for k,v in run.items() if k!='configs'})
expected=312 if with_nop else 208
assert len(summary)==expected and total_launches==expected*20
checks=[]
for r in summary:
    if len(r['active_logical_warps'])!=1:continue
    stall=1 if r['mode'].startswith('cs1_') else 4
    tail0=r['mode'].endswith('tail0');prediction=stall+9+int(tail0)
    if '_nop4_' in r['mode']:prediction=13
    hist={int(k):v for k,v in r['delta_histogram'].items()}
    checks.append(dict(prefix=r['prefix'],mask=r['mask'],sweep=r['sweep'],prediction=prediction,
                       minimum=min(hist),exact_count=hist.get(prediction,0),total=sum(hist.values()),
                       all_extra_gaps={k:v for k,v in hist.items() if k!=prediction}))
    assert min(hist)>=prediction
result=dict(status='PASS',configurations=expected,ordinary_launches=total_launches,retained_trace_samples=expected*10,
            all_full_outputs_and_launch_digests_checked=True,telemetry=telemetry,raw_files=files,
            runs=all_runs,single_warp_checks=checks,configurations_with_traces=summary,
            full_FA_timing_used=False,new_FA_parameters=[],
            limits=['Trace-span overlap is progress overlap, not the count of hardware-ready warps.',
                    'Extra single-warp gaps are retained; no front-end latency constants are fitted.',
                    'No profiler was run; explicit cubin loading with PTX JIT disabled and exact static code audit.',
                    'First snapshot times do not establish exact initial warp eligibility.'])
stem='scheduler_trace_with_nop' if with_nop else 'scheduler_clock_trace'
(p/(stem+'_result_audit.json')).write_text(json.dumps(result,indent=2)+'\n')
compact=[]
for r in summary:
    if r['sweep']==0 and r['mask'] in [1,17,4369]:
        compact.append({k:r[k] for k in ['prefix','mode','mask','delta_histogram','peak_overlap_histogram','observed_spans']})
(p/(stem+'_compact.json')).write_text(json.dumps(compact,indent=2)+'\n')
print('ALL_CLOCK_LAUNCHES_INDEPENDENTLY_PASS',total_launches,flush=True)
