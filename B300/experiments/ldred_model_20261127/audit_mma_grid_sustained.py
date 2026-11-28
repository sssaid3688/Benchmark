"""Independently verify sustained-residency records against the frozen short-run prediction."""
from pathlib import Path
from collections import Counter
import hashlib,json,statistics,struct
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
def fnv(data):
    h=14695981039346656037
    for b in data:h=((h^b)*1099511628211)&((1<<64)-1)
    return h
def describe(hist):
    hist=sorted(hist.items());n=sum(c for _,c in hist)
    def at(k):
        for v,c in hist:
            if k<c:return v
            k-=c
        raise AssertionError(k)
    return dict(count=n,min=hist[0][0],median=(at((n-1)//2)+at(n//2))/2,mean=sum(v*c for v,c in hist)/n,
                p01=at(int((n-1)*.01)),p99=at(int((n-1)*.99)),max=hist[-1][0])
plan=json.loads((p/'mma_grid_sustained_plan.json').read_text());a=json.loads((p/'mma_grid_sustained_static_audit.json').read_text())
run=json.loads((p/'mma_grid_sustained_runs.json').read_text())
assert sha((p/'mma_grid_sustained').read_bytes())==a['executable_sha256']==run['executable_sha256']
assert sha((p/'mma_grid_sustained.cu').read_bytes())==a['source_sha256'] and a['only_host_selected_rounds_and_configurations_changed']
log=p/'mma_grid_sustained_full.log';assert sha(log.read_bytes())==run['log_sha256'] and 'MAXCLUSTERS=74' in log.read_text()
tf=p/'mma_grid_sustained_full.telemetry.jsonl';states=[json.loads(s) for s in tf.read_text().splitlines()]
assert states and not any(s['foreign'] for s in states)
rows=[];files={};fnvs={};launches=0
for c in run['configs']:
    nc,nr,nt=c['clusters'],c['rounds'],c['tiles'];assert nr==512 and nt==512 and nc in [1,74]
    stem=Path(c['stem']);stem=p/stem.parent.name/stem.name
    vf=Path(str(stem)+'_values.bin');tr=Path(str(stem)+'_trace.bin')
    values=vf.read_bytes();expected=struct.pack('<f',float(nr*nt*128))*nc*65536;assert values==expected
    if nc not in fnvs:fnvs[nc]=fnv(expected)
    assert c['digests']==[fnvs[nc]]*20
    data=tr.read_bytes();ts_bytes=nc*nr*32;meta_bytes=nc*2*6*4;per_rep=ts_bytes+meta_bytes;assert len(data)==20*per_rep
    files[str(vf.relative_to(p))]=sha(values);files[str(tr.relative_to(p))]=sha(data)
    all_hist=Counter();retained=Counter();reps=[]
    for rep in range(20):
        offset=rep*per_rep;tb=memoryview(data)[offset:offset+ts_bytes];assert fnv(tb)==c['trace_digests'][rep]
        ts=struct.unpack_from('<'+str(nc*nr*4)+'Q',tb);ids=struct.unpack_from('<'+str(nc*12)+'I',data,offset+ts_bytes)
        sms=[]
        for block in range(nc*2):
            s0,s1,b,r,k,valid=ids[block*6:block*6+6];assert s0==s1 and b==block and r==block%2 and k==block//2 and valid==1;sms.append(s0)
        assert len(set(sms))==nc*2
        hist=Counter();cluster_stats=[]
        for cid in range(nc):
            ch=Counter()
            for it in range(nr):
                at=(cid*nr+it)*4;x,y,s0,s1=ts[at:at+4]
                assert 0<x<y and y-x<10000000 and s0==s1==sms[cid*2]
                if it:assert x>ts[at-3]
                ch[y-x]+=1
            hist.update(ch)
            if rep>=10:cluster_stats.append(dict(leader_sm=sms[cid*2],**describe(ch)))
        all_hist.update(hist);launches+=1
        if rep>=10:
            retained.update(hist);reps.append(dict(rep=rep,stats=describe(hist),physical_sms=sms,cluster_stats=cluster_stats))
        if rep in [9,19]:print('SUSTAINED_REPS_AUDITED',c['sweep'],nc,rep+1,flush=True)
    st=describe(retained);pred=plan['prior_prediction_cycles'];maxerr=max(abs(st['min']-pred),abs(st['max']-pred))
    rows.append(dict(sweep=c['sweep'],clusters=nc,rounds=nr,tiles=nt,ordinary_launches=20,
                     stats=st,all_window_histogram=dict(sorted(all_hist.items())),retained_window_histogram=dict(sorted(retained.items())),
                     rep_summaries=reps,predicted_window=pred,median_error=st['median']-pred,
                     all_window_error_range=[st['min']-pred,st['max']-pred],max_absolute_error=maxerr,
                     all_windows_within_frozen_tolerance=maxerr<=plan['prospective_tolerance_cycles']))
assert launches==80 and len(rows)==4 and sum(r['stats']['count'] for r in rows)==768000
gpu_values=[dict(time=s['time'],gpu_util=float(s['gpu'].split(',')[0]),sm_clock_mhz=float(s['gpu'].split(',')[1]),
                 power_w=float(s['gpu'].split(',')[3]),temperature_c=float(s['gpu'].split(',')[4])) for s in states]
result=dict(status='ALL OUTPUTS AND RECORDS PASS',ordinary_launches=80,retained_windows=768000,
            configurations=rows,raw_files=files,all_full_golden_outputs_and_launch_digests_checked=True,
            all_148_SM_checks_passed=True,same_complete_device_code_as_short_probe=True,
            no_full_FA_timing_inputs=True,new_FA_parameters=[],
            telemetry=dict(file=tf.name,sha256=sha(tf.read_bytes()),samples=len(states),
                           power_w_range=[min(x['power_w'] for x in gpu_values),max(x['power_w'] for x in gpu_values)],
                           sm_clock_mhz_values=sorted(set(x['sm_clock_mhz'] for x in gpu_values)),
                           gpu_util_range=[min(x['gpu_util'] for x in gpu_values),max(x['gpu_util'] for x in gpu_values)],
                           samples_over_900W=sum(x['power_w']>900 for x in gpu_values),samples_over_1000W=sum(x['power_w']>1000 for x in gpu_values)),
            limits=['Process-level telemetry is not a per-window or per-kernel hardware counter.',
                    'Only one stream length is used here; this is prediction validation, not a new pure-slope fit.',
                    'No softmax/TMA/native operand competition; does not identify full FA bottleneck.'])
(p/'mma_grid_sustained_result_audit.json').write_text(json.dumps(result,indent=2)+'\n')
summary={k:v for k,v in result.items() if k!='raw_files'}
summary['configurations']=[{k:v for k,v in r.items() if k not in ['all_window_histogram','retained_window_histogram','rep_summaries']} for r in rows]
(p/'mma_grid_sustained_summary.json').write_text(json.dumps(summary,indent=2)+'\n')
print('ALL_SUSTAINED_OUTPUTS_INDEPENDENTLY_PASS',launches,flush=True)
print(json.dumps(summary,indent=2),flush=True)
