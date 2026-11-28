"""Select one host configuration per profiler process; require unchanged device code."""
from pathlib import Path
import hashlib,json,re,subprocess
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
parent=json.loads((p/'mma_grid_scale_static_audit.json').read_text())
base=json.loads((p/'mma_grid_scale_plan.json').read_text())
src=(p/'mma_grid_scale.cu').read_text()
old='if(argc<2)return 2;std::string dir=argv[1];bool smoke=argc>2&&!strcmp(argv[2],"smoke");int rounds=smoke?2:32;'
new='if(argc!=4)return 2;std::string dir=argv[1];bool smoke=false;int rounds=32;int requested_clusters=std::atoi(argv[2]),requested_tiles=std::atoi(argv[3]);if(requested_clusters!=74||(requested_tiles!=64&&requested_tiles!=128&&requested_tiles!=256&&requested_tiles!=512))return 2;'
assert src.count(old)==1;src=src.replace(old,new)
assert src.count('sweep<(smoke?1:2)')==1;src=src.replace('sweep<(smoke?1:2)','sweep<1')
src=src.replace('std::vector<int>{1,8,37,74}','std::vector<int>{requested_clusters}').replace('std::vector<int>{64,128,256,512}','std::vector<int>{requested_tiles}')
f=p/'mma_grid_ncu.cu';assert not f.exists();f.write_text(src)
cmd=[str(f) if x==str(p/'mma_grid_scale.cu') else str(p/'mma_grid_ncu') if x==str(p/'mma_grid_scale') else x for x in base['build_command']]
ncu='/opt/nvidia/nsight-compute/2025.3.1/ncu'
plan=dict(status='FROZEN BEFORE BASE-CLOCK GPU DATA',clusters=74,rounds=32,warmups=10,samples=10,
          order=[64,256,128,512,512,128,256,64],training_lengths=[64,256],heldout_lengths=[128,512],
          conditions=dict(clock_control='base',pipeline_boost_state='stable',cache_control='none',replay_mode='kernel'),
          metrics=['gpu__time_duration.sum','gpc__cycles_elapsed.avg.per_second','sm__cycles_elapsed.avg'],
          hardware_only=True,SourceCounters=False,globaltimer=False,
          require_one_pass_per_profiled_launch=True,require_loaded_complete_machine_code_match=True,
          expected_service_cycles_per_pair=512,relative_slope_tolerance=.01,holdout_all_window_tolerance_cycles=256,
          inference_limits=['This tests the base/stable profiler regime jointly; it does not isolate clock from boost-state effects.',
                            'No full-FA timing/cycle input and no fitted FA overhead.',
                            'Whole-kernel hardware counters provide clock/regime context; stream slope uses local same-SM timestamps.'],
          references=['https://docs.nvidia.com/nsight-compute/NsightComputeCli/#profiling',
                      'https://docs.nvidia.com/nsight-compute/ProfilingGuide/#replay'],
          installed_ncu_version=subprocess.check_output([ncu,'--version'],text=True),build_command=cmd)
(p/'mma_grid_ncu_plan.json').write_text(json.dumps(plan,indent=2)+'\n')
r=subprocess.run(cmd,capture_output=True,text=True);(p/'mma_grid_ncu_build.log').write_text(r.stdout+r.stderr);assert r.returncode==0,r.stderr
dump='/usr/local/cuda-13.0/bin/cuobjdump';b=p/'mma_grid_ncu'
sass=subprocess.check_output([dump,'--dump-sass',str(b)],text=True);(p/'mma_grid_ncu.sass').write_text(sass)
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
xs=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,sass)]
assert xs==parent['full_machine_words'] and sass.count('Function :')==1
assert '.entry' not in subprocess.check_output([dump,'--dump-ptx',str(b)],text=True)
a=dict(status='STATIC PASS; all1624deviceinstructionsandcontrolsidentical',executable_sha256=sha(b.read_bytes()),
       source_sha256=sha(f.read_bytes()),parent_executable_sha256=parent['executable_sha256'],
       only_host_configuration_selection_changed=True,no_PTX_fallback=True,device_instruction_count=len(xs))
(p/'mma_grid_ncu_static_audit.json').write_text(json.dumps(a,indent=2)+'\n');print('MMA_GRID_NCU_STATIC_IDENTICAL',len(xs),flush=True)
