"""Check frozen38-cycle candidate on every unroll holdout, without refitting it."""
from pathlib import Path
from collections import defaultdict
import hashlib,json,statistics,struct
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
def fnv(b):
    h=14695981039346656037
    for x in b:h=((h^x)*1099511628211)&((1<<64)-1)
    return str(h)
plan=json.loads((p/'ready_wait_unroll_plan.json').read_text());variants={r['checks']:r for r in plan['records']}
runs=json.loads((p/'ready_wait_unroll_runs.json').read_text());assert len(runs)==9
assert [r['checks'] for r in runs[3:]]==plan['order']
files={};configs=[];launches=0;goldens={};telemetry=[]
for run in runs:
    v=variants[run['checks']];assert sha((p/v['filename']).read_bytes())==v['sha256']==run['executable_sha256']
    log=p/(run['key']+'.log');records=[json.loads(s) for s in log.read_text().splitlines() if s.startswith('{')]
    assert records==run['records'] and 'READY_WAIT_ALL_PASS' in log.read_text()
    mon=p/(run['key']+'.telemetry.jsonl');states=[json.loads(s) for s in mon.read_text().splitlines()]
    assert states and all(not s['foreign'] for s in states);telemetry+=states
    files[log.name]=sha(log.read_bytes());files[mon.name]=sha(mon.read_bytes())
    groups=defaultdict(list)
    for r in records:groups[r['key']].append(r)
    smoke=run['mode']=='smoke';assert len(groups)==(2 if smoke else 6)
    for key,rows in groups.items():
        assert [r['rep'] for r in rows]==list(range(1 if smoke else 20))
        active=rows[0]['active'];n=rows[0]['iterations'];complete=rows[0]['complete'];count=run['checks']
        f=p/(run['key']+'_outputs')/(key+'.bin');b=f.read_bytes();assert len(b)==6400*len(rows)
        files[str(f.relative_to(p))]=sha(b);spans=[]
        for r in rows:
            blob=b[r['rep']*6400:(r['rep']+1)*6400];vals=struct.unpack('<1536I',blob[:6144]);clocks=struct.unpack('<32Q',blob[6144:])
            assert fnv(blob[:6144])==r['output_fnv'] and fnv(blob[6144:])==r['clock_fnv']
            base=vals[2];assert base%8==0
            for t in range(512):
                on=t//32<active;assert vals[t*3:t*3+3]==(count*n*complete if on else 0,base+(8 if on and not complete else 0),base)
            ws=[]
            for w in range(16):
                begin,end=clocks[w*2:w*2+2]
                if w<active:assert begin>0 and end>begin;ws.append(end-begin)
                else:assert begin==end==0
            assert max(ws)==r['max_span'] and r['warmup']==(not smoke and r['rep']<10)
            if smoke or r['rep']>=10:spans.append(max(ws))
            k=(count,active,n,complete,r['rep'])
            if k in goldens:assert goldens[k]==blob[:6144]
            else:goldens[k]=blob[:6144]
            launches+=1
        configs.append(dict(process=run['key'],order=run['mode'],checks=count,active=active,iterations=n,smoke=smoke,
                            samples=spans,minimum=min(spans),median=statistics.median(spans),mean=statistics.mean(spans)))
assert launches==726 and sum(not c['smoke'] for c in configs)==36
fits=[]
for run in runs[3:]:
    count=run['checks'];prediction=variants[count]['predicted_cycles_per_outer_iteration']
    for active in plan['active_warps']:
        cs={c['iterations']:c for c in configs if c['process']==run['key'] and c['active']==active};assert sorted(cs)==[16,64,256]
        stats={}
        for stat in ['minimum','median','mean']:
            slope=(cs[256][stat]-cs[16][stat])/240;intercept=cs[16][stat]-16*slope
            residuals=[v-(64*slope+intercept) for v in cs[64]['samples']]
            stats[stat]=dict(observed_cycles_per_outer_iteration=slope,predicted_cycles_per_outer_iteration=prediction,
                             observed_minus_predicted_per_check=(slope-prediction)/count,
                             heldout_sample_residuals=residuals,heldout_max_abs_error=max(abs(v) for v in residuals),
                             slope_within_frozen_tolerance=abs(slope-prediction)/count<=plan['per_check_slope_absolute_tolerance_cycles'])
        fits.append(dict(process=run['key'],checks=count,active=active,order=run['mode'],statistics=stats,
                         predicted_parameter_unmodified=True,
                         all_selected_slope_checks_pass=all(stats[s]['slope_within_frozen_tolerance'] for s in ['minimum','median']),
                         heldout_windows_pass=stats['median']['heldout_max_abs_error']<=plan['all_heldout_window_tolerance_cycles']))
passed=all(f['all_selected_slope_checks_pass'] and f['heldout_windows_pass'] for f in fits)
summary=dict(status='FROZEN HOLDOUT MODEL PASS' if passed else 'FROZEN HOLDOUT MODEL REJECTED',
             ordinary_launches=launches,smoke_launches=6,formal_configurations=36,formal_measured_launches=360,
             all_full_output_counts_and_stamps_passed=True,all_forward_reverse_output_bytes_identical=True,
             candidate_ready_result_cycles=38,candidate_loop_branch_cycles=10,
             candidate_parameters_unchanged_after_holdouts=True,all_frozen_checks_passed=passed,
             full_FA_timing_used=False,fits=fits,
             interpretation='Independent conditional38-cycle single-check result model, including explicitly audited per-kernel control work; no complete FA timing used.',
             limits=['Fits validate these isolated ready-address-feedback streams and tested warp layouts.',
                     '38 is not a universal wait duration; late producers, retries, quorum and native operand addressing remain distinct.',
                     'Taken-loop-branch10 is validated only for these layouts, not all backward branches.'])
audit=dict(summary=summary,configurations=configs,raw_sha256=files,telemetry_samples=len(telemetry),foreign_apps_observed=False,
           plan_sha256=sha((p/'ready_wait_unroll_plan.json').read_bytes()))
dest=p/'ready_wait_unroll_result_audit.json';assert not dest.exists();dest.write_text(json.dumps(audit,indent=2)+'\n')
(p/'ready_wait_unroll_summary.json').write_text(json.dumps(summary,indent=2)+'\n')
print(summary['status'],launches)
for f in fits:print(f['checks'],f['active'],f['order'],f['statistics']['median']['observed_cycles_per_outer_iteration'],
                   'pred',f['statistics']['median']['predicted_cycles_per_outer_iteration'],
                   'windowmax',f['statistics']['median']['heldout_max_abs_error'],f['all_selected_slope_checks_pass'],f['heldout_windows_pass'])
