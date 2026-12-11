"""Fresh same-input/native-reference gates for the full-math experiment."""
import ast
import hashlib
import json
from pathlib import Path
import shutil
H=Path(__file__).resolve().parent;P=H.parent
base=P/'lp_mma_wait_cpu_v1/run.py'
assert hashlib.sha256(base.read_bytes()).hexdigest()=='7dfc2ff30d8cfa03cd69be763a249f28fd2dcd459b61a6446157bfd3d9a4d4f7'
s=base.read_text()
start=s.index('def provenance(a):');end=s.index('\ndef smoke_gate(',start)
s=s[:start]+'''def provenance(a):
    manifest=validate(a.overlay)
    assert sha(OLD_MANIFEST.read_bytes())==OLD_SHA
    gate=json.loads(OLD_MANIFEST.read_text())
    assert gate['status']=='PASS_SW32_CORRECTNESS_SAME_QUANTIZED_INPUTS' and gate['required_full_suite_complete']
    assert gate['driver_sha256']==sha((P/'run_lp_sw32_smoke.py').read_bytes())
    row=next(r for r in gate['runs'] if r['arm']=='hw32' and r['sequence']==8193)
    wp=Path(row['worker_json']);assert sha(wp.read_bytes())==row['worker_sha256']
    prior=json.loads(wp.read_text());assert prior['finite'] and prior['repeat_bitwise_equal'] and prior['AOT_roundtrip_bitwise_equal'] and prior['against_original_bf16_FP32_golden']['pass']
    raw=(wp.parent/'compiled.cubin').read_bytes()
    assert sha(raw)==prior['cubin_sha256']=='1fa1d5c2e94186237a40fe87f438dc0cc5d409871be87ed132bc046ec3ef4145'
    parent=dict(cubin=str(wp.parent/'compiled.cubin'),sha256=sha(raw),worker_json=str(wp))
    selected=dict(parent,changed_bytes=[])
    prov=dict(driver_sha256=sha(Path(__file__).read_bytes()),overlay_manifest_sha256=sha((a.overlay/'manifest.json').read_bytes()),
              prepare_sha256=sha((HERE/'prepare.py').read_bytes()),old_manifest_sha256=OLD_SHA,
              resident_monitor_sha256=sha((HERE/'resident_gap.py').read_bytes()),helpers={n:sha((P/n).read_bytes()) for n in ('run_lp_sw32_runtime.py','idle_resident_monitor.py','extract_lp_ncu_cubin.py')})
    return manifest,parent,selected,prov
''' +s[end:]
for a,b in [
 ('Independent QK0 completion-wait placement experiment','Complete native-FA QK0 completion-wait placement experiment'),
 ("P/'lp_stats_value_cpu_v1/smoke_v3/gate.json'","P/'lp_sw32_smoke_full_v1/smoke.json'"),
 ('d6128ec7e0506137944dc568d100390b0ffa773fc828d97151825e4f1ad9f9b8','f6cecb1ee39b90fbbe4cb1edd24c59188e79a67508148c93c1cfaa419097229e'),
 ('PASS_MMA_WAIT','PASS_NATIVE_WAIT'),
 ('correct_FA_claim=False','correct_FA_math_preserved=True'),
 ("prior['output_digest']","prior['output']"),
 ("                assert treatment['opcode_counts'].get('LDTM',0)==0 and treatment['opcode_counts'].get('STTM',0)==0", "                assert baseline['against_original_bf16_FP32_golden']['pass'] and treatment['against_original_bf16_FP32_golden']['pass']\n                assert baseline['opcode_counts'].get('LDTM.STAT.x32.MAX.F32',0)==treatment['opcode_counts'].get('LDTM.STAT.x32.MAX.F32',0)")
]:
    assert a in s,a;s=s.replace(a,b)
anchor="        x=json.loads(f.read_text());assert x['finite'] and x['repeat_bitwise_equal'] and x['control_bitwise_equal']"
assert s.count(anchor)==1;s=s.replace(anchor,anchor+" and x['against_original_bf16_FP32_golden']['pass']")
anchor="        if a.phase=='smoke':\n            rec['inputs']="
assert s.count(anchor)==1
s=s.replace(anchor,"""        if a.phase=='smoke':
            golden=bench.reference(torch,*original,chunk=128)
            rec['against_original_bf16_FP32_golden']=bench.quality(torch,output,golden)
            assert rec['against_original_bf16_FP32_golden']['pass']
            del golden
            rec['inputs']=""")
anchor="assert r['repeat_stress_calls']==20"
assert s.count(anchor)==1;s=s.replace(anchor,anchor+" and r['against_original_bf16_FP32_golden']['pass']")
ast.parse(s)
target=H/'run.py';assert not target.exists();target.write_text(s)
shutil.copyfile(P/'lp_mma_wait_cpu_v1/resident_gap.py',H/'resident_gap.py')
m=dict(parent_sha256=hashlib.sha256(base.read_bytes()).hexdigest(),driver_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),monitor_sha256=hashlib.sha256((H/'resident_gap.py').read_bytes()).hexdigest())
(H/'runner_manifest.json').write_text(json.dumps(m,indent=2)+'\n');print(json.dumps(m))
