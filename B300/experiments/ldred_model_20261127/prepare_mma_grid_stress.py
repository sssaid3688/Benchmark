"""Extend host-selected residency duration; require identical complete device words."""
from pathlib import Path
import hashlib,json,re,subprocess
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
base=json.loads((p/'mma_grid_scale_plan.json').read_text());old=json.loads((p/'mma_grid_scale_static_audit.json').read_text())
src=(p/'mma_grid_scale.cu').read_text()
assert src.count('int rounds=smoke?2:32;')==1
src=src.replace('int rounds=smoke?2:32;','int rounds=smoke?2:4096;')
assert src.count('std::vector<int>{1,8,37,74}')==1 and src.count('std::vector<int>{64,128,256,512}')==1
src=src.replace('std::vector<int>{1,8,37,74}','std::vector<int>{1,74}').replace('std::vector<int>{64,128,256,512}','std::vector<int>{512}')
f=p/'mma_grid_stress.cu';assert not f.exists();f.write_text(src)
cmd=[str(f) if x==str(p/'mma_grid_scale.cu') else str(p/'mma_grid_stress') if x==str(p/'mma_grid_scale') else x for x in base['build_command']]
plan=dict(status='FROZEN BEFORE STRESS DATA',rounds=4096,clusters=[1,74],tiles=[512],sweeps=2,warmups=10,samples=10,
          reason='Short-run telemetry showed only126..232W process-level samples; sustained power regime was not validated.',
          device_code_must_equal='mma_grid_scale',comparison='Prior full-device median512*n+337, all window residuals retained',
          prior_prediction_cycles=262481,prospective_tolerance_cycles=256,
          limits=['A single long length validates the total-window prediction, not a newly fitted pure slope.',
                  'Power/clock telemetry is process-level context, not per-window counters.',
                  'No complete FA timing or cycles used.'],build_command=cmd,source_sha256=sha(f.read_bytes()))
(p/'mma_grid_stress_plan.json').write_text(json.dumps(plan,indent=2)+'\n')
r=subprocess.run(cmd,capture_output=True,text=True);(p/'mma_grid_stress_build.log').write_text(r.stdout+r.stderr);assert r.returncode==0,r.stderr
dump='/usr/local/cuda-13.0/bin/cuobjdump';b=p/'mma_grid_stress'
sass=subprocess.check_output([dump,'--dump-sass',str(b)],text=True);(p/'mma_grid_stress.sass').write_text(sass)
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
xs=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,sass)]
assert xs==old['full_machine_words'] and sass.count('Function :')==1
assert '.entry' not in subprocess.check_output([dump,'--dump-ptx',str(b)],text=True)
a=dict(status='STATIC PASS; every device instruction and control bit identical',executable_sha256=sha(b.read_bytes()),
       source_sha256=sha(f.read_bytes()),same_device_instruction_count=len(xs),only_host_selected_rounds_and_configurations_changed=True,
       parent_executable_sha256=old['executable_sha256'],no_PTX_fallback=True)
(p/'mma_grid_stress_static_audit.json').write_text(json.dumps(a,indent=2)+'\n');print('STRESS_STATIC_PASS_IDENTICAL_DEVICE_WORDS',len(xs),flush=True)
