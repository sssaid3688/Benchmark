"""Independent raw-output and timing audit; report residuals, not a fitted FA."""
from pathlib import Path
from collections import defaultdict
import hashlib,json,statistics,struct
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
def fnv(data):
    h=14695981039346656037
    for b in data:h=((h^b)*1099511628211)&((1<<64)-1)
    return str(h)

a=json.loads((p/'ready_wait_mode_static_audit.json').read_text())
runs=json.loads((p/'ready_wait_mode_runs.json').read_text());assert len(runs)==6
assert [r['arm'] for r in runs[2:]]==a['plan']['order']
variants={r['arm']:r for r in a['variants']};files={};goldens={};configurations=[];launches=0
telemetry=[]
for process in runs:
    arm=process['arm'];exe=p/variants[arm]['filename'];assert sha(exe.read_bytes())==process['executable_sha256']==variants[arm]['sha256']
    log=p/(process['key']+'.log');records=[json.loads(s) for s in log.read_text().splitlines() if s.startswith('{')]
    assert records==process['records'] and 'READY_WAIT_ALL_PASS' in log.read_text()
    monitor=p/(process['key']+'.telemetry.jsonl');states=[json.loads(s) for s in monitor.read_text().splitlines()]
    assert states and all(not s['foreign'] for s in states);telemetry.extend(states)
    files[log.name]=sha(log.read_bytes());files[monitor.name]=sha(monitor.read_bytes())
    groups=defaultdict(list)
    for r in records:groups[r['key']].append(r)
    smoke=process['mode']=='smoke';assert len(groups)==(2 if smoke else 12)
    for key,rows in groups.items():
        rows.sort(key=lambda x:x['rep']);assert [r['rep'] for r in rows]==list(range(1 if smoke else 20))
        active=rows[0]['active'];n=rows[0]['iterations'];complete=rows[0]['complete']
        f=p/(process['key']+'_outputs')/(key+'.bin');blob=f.read_bytes();assert len(blob)==6400*len(rows)
        files[str(f.relative_to(p))]=sha(blob);spans=[];all_warp_spans=[]
        for r in rows:
            b=blob[r['rep']*6400:(r['rep']+1)*6400];vals=struct.unpack('<1536I',b[:6144]);clocks=struct.unpack('<32Q',b[6144:])
            assert fnv(b[:6144])==r['output_fnv'] and fnv(b[6144:])==r['clock_fnv']
            base=vals[2];assert base%8==0
            for t in range(512):
                on=t//32<active;assert vals[t*3:t*3+3]==(64*n*complete if on else 0,base+(8 if on and not complete else 0),base)
            ws=[]
            for w in range(16):
                begin,end=clocks[w*2:w*2+2]
                if w<active:assert begin>0 and end>begin;ws.append(end-begin)
                else:assert begin==end==0
            assert max(ws)==r['max_span'] and r['pass']
            assert r['warmup']==(not smoke and r['rep']<10)
            if smoke or r['rep']>=10:spans.append(max(ws));all_warp_spans.append(ws)
            comparison=(active,n,complete,r['rep'])
            if comparison in goldens:assert b[:6144]==goldens[comparison]
            else:goldens[comparison]=b[:6144]
            launches+=1
        configurations.append(dict(process=process['key'],arm=arm,order=process['mode'],smoke=smoke,active=active,
                                   iterations=n,complete=complete,samples=spans,per_warp_spans=all_warp_spans,
                                   minimum=min(spans),median=statistics.median(spans),mean=statistics.mean(spans)))
assert launches==964 and sum(not c['smoke'] for c in configurations)==48
fits=[]
for process in runs[2:]:
    for active in a['plan']['active_warps']:
        rows={c['iterations']:c for c in configurations if c['process']==process['key'] and c['active']==active}
        assert sorted(rows)==[16,64,256]
        estimates={}
        for stat in ['minimum','median','mean']:
            slope=(rows[256][stat]-rows[16][stat])/(256-16)
            intercept=rows[16][stat]-16*slope;prediction=64*slope+intercept
            estimates[stat]=dict(cycles_per_outer_iteration=slope,cycles_per_test_in_dependency_stream=slope/64,
                                 intercept=intercept,heldout_iterations=64,heldout_predicted_span=prediction,
                                 heldout_statistic_residual=rows[64][stat]-prediction,
                                 heldout_all_sample_residuals=[v-prediction for v in rows[64]['samples']])
        fits.append(dict(process=process['key'],arm=process['arm'],order=process['mode'],active=active,estimates=estimates))
paired=[]
for order in ['forward','reverse']:
    for active in a['plan']['active_warps']:
        f={r['arm']:r for r in fits if r['order']==order and r['active']==active};assert set(f)=={'test','try'}
        paired.append(dict(order=order,active=active,try_minus_test_median_cycles_per_test=
                           f['try']['estimates']['median']['cycles_per_test_in_dependency_stream']-f['test']['estimates']['median']['cycles_per_test_in_dependency_stream']))
summary=dict(status='ALL FULL OUTPUTS, COUNTS, STAMPS, AND PAIRS PASS',ordinary_launches=launches,
             smoke_launches=4,formal_configurations=48,formal_measured_launches=480,
             known_true_and_false_smoke_passed=True,all_counter_outputs_match=True,all_paired_output_bytes_identical=True,
             same_complete_device_code_except_64_mode_bits=True,full_FA_timing_used=False,new_FA_parameters=[],
             fits=fits,paired_comparisons=paired,
             limitations=['Reported slope/64 still includes address selection, predicate counting and amortized loop/exit work.',
                          'No tolerance was specified for accepting a pure-instruction latency; none is inferred here.',
                          'Ready-state stream and unready smoke do not reproduce the complete native FA wait schedule.',
                          'No native FA test-wait variant is automatically selected based on these results.'])
audit=dict(summary=summary,configurations=configurations,raw_sha256=files,
           telemetry_samples=len(telemetry),foreign_apps_observed=False,
           source_sha256={n:sha((p/n).read_bytes()) for n in ['ready_wait_mode.cu','ready_wait_mode_static_audit.json','ready_wait_mode_runs.json']})
dest=p/'ready_wait_mode_result_audit.json';assert not dest.exists();dest.write_text(json.dumps(audit,indent=2)+'\n')
(p/'ready_wait_mode_summary.json').write_text(json.dumps(summary,indent=2)+'\n')
print('READY_WAIT_AUDIT_PASS',launches)
for f in fits:print(f['arm'],f['order'],f['active'],f['estimates']['median']['cycles_per_test_in_dependency_stream'],'holdout',f['estimates']['median']['heldout_statistic_residual'])
print('PAIRED',json.dumps(paired))
