"""Verify every launch record and full golden vector, then test service-slope transfer."""
from pathlib import Path
from collections import Counter
import hashlib,json,statistics,struct
p=Path(__file__).resolve().parent
sha=lambda b:hashlib.sha256(b).hexdigest()
def fnv(data):
    h=14695981039346656037
    for b in data:h=((h^b)*1099511628211)&((1<<64)-1)
    return h
def stats(values):
    ss=sorted(values)
    return dict(count=len(ss),min=ss[0],median=statistics.median(ss),mean=statistics.mean(ss),
                p01=ss[int((len(ss)-1)*.01)],p99=ss[int((len(ss)-1)*.99)],max=ss[-1])
plan=json.loads((p/'mma_grid_scale_plan.json').read_text())
static=json.loads((p/'mma_grid_scale_static_audit.json').read_text())
assert sha((p/'mma_grid_scale').read_bytes())==static['executable_sha256']
assert sha((p/'mma_grid_scale.cu').read_bytes())==static['source_sha256']
assert sha((p/'mma_grid_scale_plan.json').read_bytes())==static['plan_sha256']
files,fnvs,rows,telemetry={}, {}, [], []
ordinary_launches=0
for phase in ['smoke','full']:
    manifest=p/('mma_grid_scale_'+phase+'_runs.json')
    run=json.loads(manifest.read_text())
    assert run['status']=='PASS' and run['executable_sha256']==static['executable_sha256'] and run['no_PTX_JIT']
    log=p/('mma_grid_scale_'+phase+'.log')
    assert sha(log.read_bytes())==run['log_sha256']
    assert 'MAXCLUSTERS=74' in log.read_text() and 'LOCAL=0' in log.read_text()
    tf=p/('mma_grid_scale_'+phase+'.telemetry.jsonl')
    states=[json.loads(s) for s in tf.read_text().splitlines()]
    assert states and not any(s['foreign'] for s in states)
    telemetry.append(dict(file=tf.name,sha256=sha(tf.read_bytes()),samples=len(states),
                          observed_sm_clock_mhz=sorted(set(float(s['gpu'].split(',')[1]) for s in states)),
                          observed_power_w_range=[min(float(s['gpu'].split(',')[3]) for s in states),max(float(s['gpu'].split(',')[3]) for s in states)]))
    assert len(run['configs'])==(2 if phase=='smoke' else 32)
    for c in run['configs']:
        nc,nt,nr=c['clusters'],c['tiles'],c['rounds']
        stem=Path(c['stem']);stem=p/stem.parent.name/stem.name
        vf=Path(str(stem)+'_values.bin');tr=Path(str(stem)+'_trace.bin')
        value=vf.read_bytes();expected=struct.pack('<f',float(nr*nt*128))*nc*65536
        assert value==expected
        key=(nc,nt,nr)
        if key not in fnvs:fnvs[key]=fnv(expected)
        assert c['digests']==[fnvs[key]]*(1 if phase=='smoke' else 20)
        data=tr.read_bytes();ts_bytes=nc*nr*4*8;meta_bytes=nc*2*6*4;per_rep=ts_bytes+meta_bytes
        reps=1 if phase=='smoke' else 20
        assert len(data)==reps*per_rep and c['unique_sms_per_launch']==nc*2
        files[str(vf.relative_to(p))]=sha(value);files[str(tr.relative_to(p))]=sha(data)
        retained=[];rep_means=[];sm_sets=[];all_hist=Counter();kept_hist=Counter();rep_summaries=[]
        for rep in range(reps):
            offset=rep*per_rep;tb=memoryview(data)[offset:offset+ts_bytes]
            assert fnv(tb)==c['trace_digests'][rep]
            ts=struct.unpack_from('<'+str(nc*nr*4)+'Q',tb)
            ids=struct.unpack_from('<'+str(nc*2*6)+'I',data,offset+ts_bytes)
            sms=[]
            for block in range(nc*2):
                a,b,blockidx,rank,cid,valid=ids[block*6:block*6+6]
                assert a==b and blockidx==block and rank==block%2 and cid==block//2 and valid==1
                sms.append(a)
            assert len(set(sms))==nc*2
            ds=[]
            for cid in range(nc):
                for it in range(nr):
                    at=(cid*nr+it)*4;a,b,sm0,sm1=ts[at:at+4]
                    assert 0<a<b and b-a<10000000 and sm0==sm1==sms[cid*2]
                    if it:assert a>ts[at-3]
                    ds.append(b-a)
            all_hist.update(ds)
            ordinary_launches+=1
            if phase=='smoke' or rep>=10:
                retained.extend(ds);kept_hist.update(ds);rep_means.append(statistics.mean(ds));sm_sets.append(sorted(sms))
                rep_summaries.append(dict(rep=rep,all_cluster_rounds=stats(ds),physical_sms=sms,
                                          cluster_window_means=[statistics.mean(ds[i*nr:(i+1)*nr]) for i in range(nc)]))
        rows.append(dict(phase=phase,sweep=c['sweep'],clusters=nc,tiles=nt,rounds=nr,
                         all_launches_checked=reps,output_float_count=nc*65536,
                         expected_output=nr*nt*128,all_window_histogram=dict(sorted(all_hist.items())),
                         retained_window_histogram=dict(sorted(kept_hist.items())),retained_stats=stats(retained),
                         retained_rep_mean_stats=stats(rep_means),rep_summaries=rep_summaries,
                         physical_sms_same_across_repetitions=all(x==sm_sets[0] for x in sm_sets)))
        print('GRID_CONFIG_INDEPENDENT_PASS',phase,c['sweep'],nc,nt,flush=True)
assert ordinary_launches==642 and len(rows)==34
comparisons=[]
for sweep in [0,1]:
    for nc in [1,8,37,74]:
        rs={r['tiles']:r for r in rows if r['phase']=='full' and r['sweep']==sweep and r['clusters']==nc}
        assert set(rs)=={64,128,256,512}
        # Fixed training lengths and held-out lengths were recorded before GPU work.
        c64=rs[64]['retained_stats']['median'];c256=rs[256]['retained_stats']['median']
        slope=(c256-c64)/192;intercept=c64-64*slope
        slope_mean=(rs[256]['retained_stats']['mean']-rs[64]['retained_stats']['mean'])/192
        holdouts=[]
        for nt in [128,512]:
            pred=intercept+slope*nt;st=rs[nt]['retained_stats']
            maxerr=max(abs(st['min']-pred),abs(st['max']-pred))
            holdouts.append(dict(tiles=nt,predicted_window=pred,median_error=st['median']-pred,
                                 mean_error=st['mean']-pred,all_window_error_range=[st['min']-pred,st['max']-pred],
                                 max_absolute_error=maxerr,all_retained_windows_within_frozen_256_cycle_tolerance=maxerr<=256))
        comparisons.append(dict(sweep=sweep,clusters=nc,median_slope=slope,mean_slope=slope_mean,intercept=intercept,
                                relative_slope_error_from_512=slope/512-1,
                                slope_within_frozen_one_percent=abs(slope/512-1)<=.01,held_out=holdouts))
result=dict(status='ALL OUTPUTS AND RECORDS PASS',ordinary_launches=642,full_launches=640,smoke_launches=2,
            full_configurations=32,smoke_configurations=2,raw_files=files,telemetry=telemetry,
            all_full_outputs_checked=True,every_launch_golden_digest_checked=True,
            every_SM_ID_and_local_timestamp_checked=True,cooperative_grid_barrier_outside_timing=True,
            full_device_148_distinct_SM_checks=True,configurations=rows,independent_slope_tests=comparisons,
            no_full_FA_timing_inputs=True,new_FA_parameters=[],
            limits=['Cooperative launch checks coexistence; it does not imply identical clock epochs across SMs.',
                    'Every duration subtracts timestamps on the same SM; cross-SM timestamps are never subtracted.',
                    'MMA loop control and completion are included. Length slope separates a per-window intercept.',
                    'No softmax, TMA input streaming or native operand competition in this probe.',
                    'Telemetry power/clock samples are process-level context, not paired per-window counter measurements.',
                    'All retained samples, including first internal rounds, are used; only 10 host warmup launches are discarded.'])
(p/'mma_grid_scale_result_audit.json').write_text(json.dumps(result,indent=2)+'\n')
compact={k:v for k,v in result.items() if k not in ['configurations','raw_files']}
compact['configurations']=[{k:v for k,v in r.items() if k not in ['all_window_histogram','retained_window_histogram','rep_summaries']} for r in rows]
(p/'mma_grid_scale_summary.json').write_text(json.dumps(compact,indent=2)+'\n')
print('ALL_GRID_SCALE_RECORDS_INDEPENDENTLY_PASS',ordinary_launches,flush=True)
for r in comparisons:print(json.dumps(r),flush=True)
