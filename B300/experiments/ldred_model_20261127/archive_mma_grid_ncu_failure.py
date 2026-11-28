"""Preserve a stopped, failed profile. Never infer usable timings or restart it."""
from pathlib import Path
import hashlib,json,subprocess,tarfile
p=Path(__file__).resolve().parent
sha=lambda b:hashlib.sha256(b).hexdigest()
alive=subprocess.run(['pgrep','-af','[r]un_mma_grid_ncu.py|[/]opt/nvidia/nsight-compute/2025.3.1/ncu'],capture_output=True,text=True)
assert alive.returncode==1 and not alive.stdout,alive.stdout
log=(p/'mma_grid_ncu_o0_n64.log').read_text()
assert 'LaunchFailed' in log and 'application returned an error code (9)' in log
assert 'MMA_GRID_SCALE_ALL_PASS' not in log and not (p/'mma_grid_ncu_runs.json').exists()
assert len(list(p.glob('mma_grid_ncu_o*.log')))==1
tele=[json.loads(s) for s in (p/'mma_grid_ncu_o0_n64.telemetry.jsonl').read_text().splitlines()]
assert tele and all(not r['foreign'] for r in tele)
trace=p/'mma_grid_ncu_o0_n64_outputs/s0_c74_n64_trace.bin'
record=dict(status='REJECTED: first hardware-only NCU profile returned LaunchFailed',
            no_controller_or_profiler_process=True,completed_configurations=0,
            valid_profiled_samples=0,automatic_retry=False,source_counters=False,globaltimer=False,
            log_sha256=sha((p/'mma_grid_ncu_o0_n64.log').read_bytes()),
            report_sha256=sha((p/'mma_grid_ncu_o0_n64.ncu-rep').read_bytes()),
            incomplete_trace_bytes=trace.stat().st_size,telemetry_samples=len(tele),foreign_apps_observed=False,
            failure_cause='Not established; do not infer a kernel correctness defect or NCU limitation from this failure alone.',
            new_FA_parameters=[],base_clock_capacity_validated=False,
            prior_unprofiled_grid_results_invalidated=False,
            gpu_apps_at_archive=subprocess.check_output(['nvidia-smi','--query-compute-apps=pid,process_name','--format=csv,noheader'],text=True).strip())
dest=p/'mma_grid_ncu_failure.json';assert not dest.exists();dest.write_text(json.dumps(record,indent=2)+'\n')
archive=p/'mma_grid_ncu_failure_raw.tar.gz';manifest=p/'mma_grid_ncu_failure_raw_manifest.json'
assert not archive.exists() and not manifest.exists()
files={}
for f in p.glob('mma_grid_ncu*'):
    if f.is_file():files[f.name]=f
    elif f.is_dir():
        for g in f.iterdir():
            assert g.is_file();files[str(g.relative_to(p))]=g
for n in ['prepare_mma_grid_ncu.py','run_mma_grid_ncu.py','archive_mma_grid_ncu_failure.py',
          'run_ablation.py','mma_grid_scale_static_audit.json']:
    files[n]=p/n
hashes={n:sha(f.read_bytes()) for n,f in sorted(files.items())}
with tarfile.open(archive,'w:gz') as tf:
    for n,f in sorted(files.items()):tf.add(f,arcname=n,recursive=False)
with tarfile.open(archive,'r:gz') as tf:
    assert {e.name:sha(tf.extractfile(e).read()) for e in tf.getmembers()}==hashes
r=dict(archive=archive.name,bytes=archive.stat().st_size,sha256=sha(archive.read_bytes()),files=hashes,
       raw_entries_verified=True,parent=subprocess.check_output(['git','rev-parse','HEAD'],cwd=p,text=True).strip())
manifest.write_text(json.dumps(r,indent=2)+'\n')
print('FAILED_NCU_RAW_PRESERVED',len(files),r['sha256'],flush=True)
