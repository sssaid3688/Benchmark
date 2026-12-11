"""Bind small-shape repeat, same-input and exact-mode binary evidence."""
import json,sys
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent
from prepare import sha,save,validate,ARMS
validate(H/'overlay_v1');pm=json.loads((H/'artifacts_v1/manifest.json').read_text());df=json.loads((H/'dataflow.json').read_text());assert df['status']=='PASS_SCORE_REGISTER_DATAFLOW'
cases={};rows=[];reference=None
for arm in ARMS:
    outputs=[]
    for policy in ('native','skip','execute'):
        f=H/f'smoke_{arm}_{policy}_8193_v1/worker/run.json';r=json.loads(f.read_text())
        assert r['status']=='PASS_SCORE_REGISTER_SMOKE' and r['finite'] and r['repeat_bitwise_equal'] and r['repeat_stress_calls']==20
        assert r['worker_sha256']==sha(H/'worker.py') and r['source_manifest_sha256']==sha(H/'overlay_v1/manifest.json')
        assert r['patch_manifest_sha256']==sha(H/'artifacts_v1/manifest.json') and r['dataflow_sha256']==sha(H/'dataflow.json')
        assert sha(f.parent/'selected.cubin')==r['selected_cubin_sha256'] and r['compiled_cubin_sha256']==pm['parent_cubin_sha256']
        assert r['resources']==pm['resources']
        if reference is None:reference=r['inputs']
        assert r['inputs']==reference
        if arm=='reload':assert r['matches_parent_oneadd_digest']
        outputs.append(r['output_digest']);cases[arm+'/'+policy]={k:r[k] for k in ('compiled_cubin_sha256','selected_cubin_sha256')};rows.append(dict(directory=f.parent.parent.name,worker_sha256=sha(f)))
    assert outputs[0]==outputs[1]==outputs[2], 'O1 rescale must match native and skipped outputs for the diagnostic'
pair=[]
for arm in ARMS:
    f=H/f'smoke_{arm}_native_8065_seed13_v1/worker/run.json';r=json.loads(f.read_text())
    assert r['status']=='PASS_SCORE_REGISTER_SMOKE' and r['finite'] and r['repeat_bitwise_equal'] and r['repeat_stress_calls']==20
    assert r['worker_sha256']==sha(H/'worker.py') and r['compiled_cubin_sha256']==pm['parent_cubin_sha256']
    assert r['selected_cubin_sha256']==cases[arm+'/native']['selected_cubin_sha256'];pair.append(r);rows.append(dict(directory=f.parent.parent.name,worker_sha256=sha(f)))
assert pair[0]['inputs']==pair[1]['inputs']
save(H/'gate.json',dict(status='PASS_SCORE_REGISTER_GATES',worker_sha256=sha(H/'worker.py'),source_manifest_sha256=sha(H/'overlay_v1/manifest.json'),
    patch_manifest_sha256=sha(H/'artifacts_v1/manifest.json'),dataflow_sha256=sha(H/'dataflow.json'),cases=cases,workers=rows,
    interpretation='Eight small-shape workers, 20 repeated outputs each. Reload reproduces original whole-oneadd digest. Both mode outputs finite and repeatable, O skip/execute/native match within each mode. No correct-FA claim for either mode.'))
print(json.dumps(dict(status='PASS_SCORE_REGISTER_GATES',workers=len(rows))))
