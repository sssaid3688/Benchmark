"""Immutable static/pre-experiment snapshot; excludes evolving runtime outputs."""
from pathlib import Path
import hashlib,json,subprocess,tarfile,time
from run_ablation import process_identity
p=Path(__file__).resolve().parent
archive=p/'fp8_dispatch_preparation_raw.tar.gz';manifest=p/'fp8_dispatch_preparation_raw_manifest.json'
assert not archive.exists() and not manifest.exists()
names={'prepare_fp8_fma_source_swap.py','run_fp8_fma_source_swap.py','fp8_fma_source_swap_static_audit.json',
       'prepare_fp8_nop_yield.py','run_fp8_nop_yield.py','fp8_nop_yield_static_audit.json',
       'dispatch_yield_candidate.py','check_dispatch_yield_candidates.py','dispatch_yield_candidates.json',
       'audit_yield_polarity_holdout.py','yield_polarity_holdout_audit.json','dispatch_yield_cpu_environment.json',
       'FP8_SOURCE_SWAP_AND_YIELD.md','archive_fp8_dispatch_preparation.py'}
dependencies={'fp8_read_controls_static_audit.json','fp8_read_slot_controls_static_audit.json','run_ablation.py',
              'fp8_fma_duty_driver','fp8_fma_duty_driver.cu','warp_partition_probe.sass','warp_partition_try0.fit.json',
              'pipeline_cycle_ex2_result.json','pipeline_cycle_bound.py','pipeline_modulo_solver.py','pipeline_issue_solver.py',
              'dependency_model.py','sass_schedule.py','issue_resource_bound.json','ldred32.sass','instruction_dispatch_model.py'}
for audit in ['fp8_fma_source_swap_static_audit.json','fp8_nop_yield_static_audit.json']:
    a=json.loads((p/audit).read_text())
    for v in a['variants']:
        f=p/v['filename'];assert hashlib.sha256(f.read_bytes()).hexdigest()==v['sha256']
        names.add(f.name);names.add(f.with_suffix('.sass').name)
        if v.get('baseline_filename'):
            b=p/v['baseline_filename'];assert hashlib.sha256(b.read_bytes()).hexdigest()==v['baseline_sha256']
            dependencies.add(b.name);dependencies.add(b.with_suffix('.sass').name)
        if f.name.startswith('fp8_read_controls_'):
            dependencies.add(f.name);dependencies.add(f.with_suffix('.sass').name)
names.update(dependencies)
processes=[]
for proc in Path('/proc').iterdir():
    if not proc.name.isdigit():continue
    try:cmd=(proc/'cmdline').read_bytes().replace(b'\0',b' ').decode()
    except (FileNotFoundError,PermissionError,ProcessLookupError,UnicodeDecodeError):continue
    if 'python3' in cmd and (str(p/'run_fp8_fma_source_swap.py') in cmd or str(p/'run_fp8_nop_yield.py') in cmd):
        if cmd.startswith('python3 '):processes.append(dict(pid=int(proc.name),identity=process_identity(int(proc.name)),cmdline=cmd))
snapshot=dict(time=time.time(),controllers=processes,
              source_swap_results_present=len(list(p.glob('fp8_fma_source_swap_*_try*.results.json'))),
              nop_yield_results_present=len(list(p.glob('fp8_nop_yield_*_try*.results.json'))),
              gpu_apps=subprocess.check_output(['nvidia-smi','--query-compute-apps=pid,process_name,used_gpu_memory','--format=csv,noheader'],text=True).splitlines())
(p/'fp8_dispatch_preparation_state.json').write_text(json.dumps(snapshot,indent=2)+'\n')
names.add('fp8_dispatch_preparation_state.json');records=[]
with tarfile.open(archive,'w:gz') as t:
    for name in sorted(names):
        f=p/name;assert f.is_file() and not f.is_symlink();b=f.read_bytes()
        records.append(dict(name=name,bytes=len(b),sha256=hashlib.sha256(b).hexdigest()))
        t.add(f,arcname=name,recursive=False)
result=dict(archive=archive.name,bytes=archive.stat().st_size,sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
            files=records,dependencies=sorted(dependencies),byte_preserving=True,pre_normalization=True,
            preparation_only=True,runtime_results_not_included=True,state=snapshot)
manifest.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k not in ('files','dependencies')},indent=2),len(records))
