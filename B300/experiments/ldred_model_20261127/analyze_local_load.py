"""Independent local-load calibration; no FA timing/throughput is read."""
from pathlib import Path
from fractions import Fraction
import collections,json,hashlib,subprocess
from dependency_model import get_path
from single_loop_bound import evaluate_loop
p=Path(__file__).resolve().parent
wide=json.loads((p/'local_load_widths_try0.results.json').read_text())
groups=collections.defaultdict(dict)
for r in wide:groups[r['sweep'],r['loads_per_iteration'],r['slots']][r['iterations']]=r
fits=[];per_loop={}
for key,rs in sorted(groups.items()):
    slope=Fraction(rs[512]['min']-rs[32]['min'],480)
    intercept=rs[32]['min']-32*slope
    holdout=rs[128]['min']-128*slope-intercept
    assert holdout==0 and intercept==101
    per_loop[key]=slope
    fits.append(dict(sweep=key[0],width=key[1],slots=key[2],loop_cycles=float(slope),
        intercept=float(intercept),held_out_128_residual=float(holdout)))
assert len(fits)==18
cal=[]
for sweep in (0,1):
    for slots in (2,8,16):
        l=(per_loop[sweep,64,slots]-per_loop[sweep,32,slots])/32
        assert l==30
        cal.append(dict(sweep=sweep,slots=slots,dependent_load_marginal_cycles=float(l)))
static=json.loads((p/'local_load_widths_static_audit.json').read_text())
graphs={}
for spec in static['kernels']:
    width=spec['width']
    path=get_path(p/f'local_load_width{width}.sass',[(int(spec['body_start'],16),int(spec['body_end_exclusive'],16))])
    g=evaluate_loop(path,lambda i,k:30 if k=='wrbar' and i['asm'].startswith('LDL.64 ') else 0)
    fixed=sum(e['cycles'] for e in g['certificate'] if e['reason']=='encoded_issue_delay')
    assert fixed==(13 if width==128 else 7)
    assert len([e for e in g['certificate'] if e['reason']=='wrbar:LDL.64'])==width
    assert g['cycles']==30*width+fixed
    residuals={str(k):float(v-g['cycles']) for k,v in per_loop.items() if k[1]==width}
    assert set(residuals.values())=={4.0}
    graphs[width]=dict(graph=g,unassigned_loop_cost_cycles=4,
        note='Common four-cycle residual is not transferred to any FA instruction or branch')
predicted128=128*30+11+6
assert all(v==predicted128 for k,v in per_loop.items() if k[1]==128)
baseline=json.loads((p/'local_load_probe_try0.results.json').read_text())
bg=collections.defaultdict(dict)
for r in baseline:bg[r['sweep'],r['mask'],r['slots']][r['iterations']]=r
controls=[]
for key,rs in sorted(bg.items()):
    slope=Fraction(rs[512]['min']-rs[32]['min'],480*64)
    intercept=rs[32]['min']-32*64*slope
    residual=rs[128]['min']-128*64*slope-intercept
    controls.append(dict(sweep=key[0],mask=key[1],slots=key[2],
        measured_composite_cycles_per_load=float(slope),held_out_residual_cycles=float(residual),
        accepted_for_result_latency=key[1]==8192 and key[2] in (2,8,16)))
artifacts=[]
for name,count in [('local_load_probe',72),('local_load_widths',54)]:
    raw=(p/name).read_bytes();runtime=Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8')/('b300_fa_'+name)
    assert raw==runtime.read_bytes()
    pt=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-ptx',str(runtime)],text=True)
    assert '.entry' not in pt and '.version' not in pt
    records=json.loads((p/(name+'_try0.results.json')).read_text())
    assert len(records)==count and all(len(r['samples'])==10 for r in records)
    tele=[json.loads(l) for l in (p/(name+'_try0.telemetry.jsonl')).read_text().splitlines()]
    assert tele and all(not r['foreign'] for r in tele)
    artifacts.append(dict(name=name,sha256=hashlib.sha256(raw).hexdigest(),configs=count,
        all_20_launches_per_config_golden_checked=True,no_foreign_apps_sampled=True,
        runtime_copy_matches=True,no_ptx_fallback=True))
result=dict(status='PASS: conditional small-working-set LDL.64 dependency result = 30 cycles',
    result_cycles=30,calibration_widths=[32,64],held_out_width=128,
    width128_extra_copy_encoded_cycles=6,width128_predicted_loop_cycles=predicted128,
    fit_iterations=[32,512],held_out_iterations=[128],fits=fits,calibrations=cal,
    native_loop_graphs=graphs,working_set_controls=controls,artifacts=artifacts,
    actual_device_memory_sass_not_profiled=True,full_fa_timing_used=False,
    limitations=['Conditional transfer of marginal dependent-load cost to native LDL.64 result waits',
        'Only default LDL.64, full-warp coalesced access, 2/8/16 slots and 179632 dynamic shared bytes',
        'LDL.LU was not calibrated; PTX modifiers compiled to identical native default LDL',
        'Large-working-set and multi-warp slowdown is not promoted to a universal latency',
        'Common four-cycle loop residual remains unidentified and is not assigned to FA'])
(p/'local_load_result_model.json').write_text(json.dumps(result,indent=2))
print('LOCAL_RESULT_MODEL_PASS',len(fits),'fits; LDL result',30,'; held-out width128',predicted128)
