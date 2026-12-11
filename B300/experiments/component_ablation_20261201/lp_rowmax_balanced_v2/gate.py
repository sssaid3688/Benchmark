"""Require same-input bitwise equality of all max variants and O policies."""
import json
from pathlib import Path
from prepare import H,sha,save,validate,ARMS
validate(H/'overlay_v1');pm=json.loads((H/'artifacts_v1/manifest.json').read_text());df=json.loads((H/'dataflow.json').read_text());assert df['status']=='PASS_ROWMAX_DATAFLOW'
cases={};rows=[];reference=None;output=None
for arm in ARMS:
    for policy in ('native','skip','execute'):
        f=H/f'smoke_{arm}_{policy}_8193_v1/worker/run.json';r=json.loads(f.read_text())
        assert r['status']=='PASS_ROWMAX_SMOKE' and r['finite'] and r['repeat_bitwise_equal'] and r['same_common_control'] and r['repeat_stress_calls']==20 and r['reference_forward_calls']==1
        assert r['worker_sha256']==sha(H/'worker.py') and r['source_manifest_sha256']==sha(H/'overlay_v1/manifest.json')
        assert r['patch_manifest_sha256']==sha(H/'artifacts_v1/manifest.json') and r['dataflow_sha256']==sha(H/'dataflow.json')
        assert sha(f.parent/'selected.cubin')==r['selected_cubin_sha256'] and r['compiled_cubin_sha256']==pm['parent_cubin_sha256']
        assert r['resources']==pm['resources']
        if reference is None:reference=r['inputs'];output=r['output_digest']
        assert r['inputs']==reference and r['output_digest']==output
        cases[arm+'/'+policy]={k:r[k] for k in ('compiled_cubin_sha256','selected_cubin_sha256')};rows.append(dict(directory=f.parent.parent.name,worker_sha256=sha(f)))
reference=output=None
for arm in ARMS:
    f=H/f'smoke_{arm}_native_8065_seed13_v1/worker/run.json';r=json.loads(f.read_text())
    assert r['status']=='PASS_ROWMAX_SMOKE' and r['finite'] and r['repeat_bitwise_equal'] and r['same_common_control'] and r['repeat_stress_calls']==20 and r['reference_forward_calls']==1
    assert r['worker_sha256']==sha(H/'worker.py') and r['compiled_cubin_sha256']==pm['parent_cubin_sha256']
    assert r['selected_cubin_sha256']==cases[arm+'/native']['selected_cubin_sha256']
    if reference is None:reference=r['inputs'];output=r['output_digest']
    assert r['inputs']==reference and r['output_digest']==output
    rows.append(dict(directory=f.parent.parent.name,worker_sha256=sha(f)))
save(H/'gate.json',dict(status='PASS_ROWMAX_GATES',worker_sha256=sha(H/'worker.py'),source_manifest_sha256=sha(H/'overlay_v1/manifest.json'),
    patch_manifest_sha256=sha(H/'artifacts_v1/manifest.json'),dataflow_sha256=sha(H/'dataflow.json'),cases=cases,workers=rows,
    interpretation='12 small-shape workers, 20 repeated outputs each. All max variants share bitwise output on identical inputs. O skip/native/execute also match with the common frozen maximum. Intentionally changed FA math, not a normal FA accuracy claim.'))
print(json.dumps(dict(status='PASS_ROWMAX_GATES',workers=len(rows))))
