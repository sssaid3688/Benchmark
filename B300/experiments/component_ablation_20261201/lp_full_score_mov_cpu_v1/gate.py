"""Verify every smoke case and exact preserved work before formal captures."""
from collections import Counter
import json,sys
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P))
from prepare import validate,sha,save,ARMS
from prepare_recompiled_corr_policy import parse_sections,opcode
validate(H/'overlay_v1')
allrows=[];cases={}
for arm in ARMS:
    for policy in ('native','skip','execute'):
        d=H/f'smoke_{arm}_{policy}_8193_v1';f=d/'worker/run.json';r=json.loads(f.read_text())
        assert r['status']=='PASS_FULL_SCORE_EXP_SMOKE' and r['finite'] and r['repeat_bitwise_equal'] and r['repeat_stress_calls']==20
        assert r['worker_sha256']==sha(H/'worker.py') and r['source_manifest_sha256']==sha(H/'overlay_v1/manifest.json')
        assert sha(d/'worker/compiled.cubin')==r['compiled_cubin_sha256'] and sha(d/'worker/selected.cubin')==r['selected_cubin_sha256']
        cases[arm+'/'+policy]=dict(compiled_cubin_sha256=r['compiled_cubin_sha256'],selected_cubin_sha256=r['selected_cubin_sha256'])
        allrows.append(dict(directory=d.name,worker_record_sha256=sha(f),output_digest=r['output_digest'],record=r))
for q in (127,257,8065):
    pair=[]
    for arm in ARMS:
        d=H/f'smoke_{arm}_native_{q}_seed13_v1';f=d/'worker/run.json';r=json.loads(f.read_text())
        assert r['status']=='PASS_FULL_SCORE_EXP_SMOKE' and r['finite'] and r['repeat_bitwise_equal'] and r['repeat_stress_calls']==20 and r['AOT_or_execute_bitwise_equal']
        assert r['worker_sha256']==sha(H/'worker.py') and r['source_manifest_sha256']==sha(H/'overlay_v1/manifest.json')
        if arm=='control':assert r['quality']['pass']
        if q==8065:assert r['compiled_cubin_sha256']==cases[arm+'/native']['compiled_cubin_sha256']
        pair.append(r);allrows.append(dict(directory=d.name,worker_record_sha256=sha(f),output_digest=r['output_digest'],record=r))
    assert pair[0]['inputs']==pair[1]['inputs']
base=next(x['record'] for x in allrows if x['directory']=='smoke_control_native_8193_v1')
new=next(x['record'] for x in allrows if x['directory']=='smoke_score_mov_native_8193_v1')
assert base['quality']['pass'] and base['inputs']==new['inputs']
for x in allrows:
    r=x['record']
    if r['shape'][2]==8193:assert r['inputs']==base['inputs']
    if r['policy']=='execute':assert r['output_digest']==next(y['output_digest'] for y in allrows if y['record']['arm']==r['arm'] and y['record']['policy']=='native' and y['record']['shape'][2]==8193)
c0=Counter(base['opcode_counts']);c1=Counter(new['opcode_counts']);delta={k:c1[k]-c0[k] for k in c0.keys()|c1.keys() if c1[k]!=c0[k]}
assert delta=={'MUFU.EX2':-256},delta
assert c0['MUFU.EX2']==257 and c1['MUFU.EX2']==1
assert base['resources']==new['resources']
for q in (127,257,8065):
    b,n=[next(x['record'] for x in allrows if x['record']['shape'][2]==q and x['record']['arm']==a) for a in ARMS]
    for op in c0:
        if op.startswith(('UTC','UTMA','LDTM','STTM','BAR','SYNCS','FENCE','FADD','FMUL','FFMA','F2FP')):assert b['opcode_counts'].get(op,0)==n['opcode_counts'].get(op,0),(q,op)
body=next(iter(parse_sections((H/'smoke_score_mov_native_8193_v1/worker/compiled.sass').read_text()).values()))
i=next(i for i,x in enumerate(body) if opcode(x)=='MUFU.EX2')
result=dict(status='PASS_FULL_SCORE_EXP_GATES',worker_sha256=sha(H/'worker.py'),source_manifest_sha256=sha(H/'overlay_v1/manifest.json'),
    cases=cases,workers=allrows,opcode_delta=delta,remaining_exp_context=body[max(0,i-6):i+9],
    interpretation='All 256 static score EX2 (prologue plus steady-state) removed via opaque identity (no replacement MOV survives); one rescale EX2 retained. Every other FP arithmetic, conversion, MMA, data-movement and synchronization count retained. No other opcode count changes; scheduling/register assignment and relocation differences still require auditing. Source is diagnostic, not correct FA.')
save(H/'gate.json',result);print(json.dumps(dict(status=result['status'],workers=len(allrows),opcode_delta=delta,remaining_exp_context=result['remaining_exp_context']),indent=2))
