import json,tarfile,hashlib
from pathlib import Path
import prepare_combo_timeline as b
P=Path(__file__).resolve().parent
out=P/'combo_timeline_final_cpu_evidence';out.mkdir(exist_ok=True)
m=json.loads((P/'combo_timeline_build_resumed_v2/build_manifest.json').read_text())
(out/'build_manifest.json').write_bytes((P/'combo_timeline_build_resumed_v2/build_manifest.json').read_bytes())
policy=P/'combo_timeline_policy_build/policy_manifest.json'
if policy.exists():
 p=json.loads(policy.read_text());print('POLICY',p['status'],[(v['source_arm'],v['policy']) for v in p['variants']]);(out/'policy_manifest.json').write_bytes(policy.read_bytes())
 for v in p['variants']:
  name=v['source_arm']+'_'+v['policy']+'.selected.sass'
  (out/name).write_bytes((policy.parent/name).read_bytes())
 failed=policy.parent/'failed_late_flag_gate_manifest.json'
 if failed.exists():(out/failed.name).write_bytes(failed.read_bytes())
source_audit=[]
for arm in m['arms']:
 s=(P/'combo_timeline_build_resumed_v2'/(arm['arm']+'.sass')).read_text()
 (out/(arm['arm']+'.selected.sass')).write_text('\n'.join('Function :'+v for v in s.split('Function :')[1:] if 'Sm100FmhaFwdMainloopTmaWarpspecializedMxfp8' in v.splitlines()[0] and 'VariableLength' not in v.splitlines()[0] and ('NoMask' in v.splitlines()[0] or 'ResidualMask' in v.splitlines()[0])))
 (out/(arm['arm']+'.resources')).write_bytes((P/'combo_timeline_build_resumed_v2'/(arm['arm']+'.resources')).read_bytes())
 src=Path(arm['executable']).parent/'src';host=(src/b.tl.HOST_NAME).read_text();main=(src/b.MAIN).read_text();header=(src/'timeline_probe.hpp').read_text()
 assert 'MXFP8_TL_CORR_FLAG(t, false);  // reset actual-path flag before the guard' in main
 assert 'MXFP8_TL_CORR_FLAG(t, true);  // actual body entry, never natural predicate' in main
 assert 'volatile unsigned* actual_flag' in header and '*actual_flag = 1u + unsigned(need);' in header
 assert 'if (r >= 10 && r < 14 && (s == 6 || s == 7) && h_flag[c][r-10][t] != 2) continue;' in host
 assert "<< ',' << (h_flag[c][r-10][t]-1)" in host
 assert 'cudaMemset(tl_ptr, 0, sizeof(g_tl2_corr_flag));' in host
 assert str(src/b.tl.HOST_NAME) in arm['commands']['compile']
 source_audit.append(dict(arm=arm['arm'],host_filter_actual_path=True,source_reset_set_volatile=True,
   source_sha256={n:hashlib.sha256((src/n).read_bytes()).hexdigest() for n in [b.MAIN,b.LOAD,b.tl.HOST_NAME,'timeline_probe.hpp']}))
(out/'source_boundary_audit.json').write_text(json.dumps(dict(status='CPU_SOURCE_BOUNDARIES_PASS',GPU_launches=0,arms=source_audit),indent=2)+'\n')
with tarfile.open(P/'combo_timeline_final_cpu_evidence.tar.xz','w:xz') as t:t.add(out,arcname=out.name)
print('CPU_EVIDENCE_DONE')
