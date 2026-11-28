"""Run the single-variable correctness control once, with no implicit retries."""
import hashlib,json,os
from run_ablation import OUT,monitored_run
from audit_ready_single import inspect_run
plan=json.loads((OUT/'ready_phase_plan.json').read_text());exe=OUT/plan['variant']
assert hashlib.sha256(exe.read_bytes()).hexdigest()==plan['variant_sha256']
prefix=OUT/'ready_phase_stable_smoke';folder=OUT/(prefix.name+'_outputs')
assert not folder.exists() and not prefix.with_suffix('.log').exists();folder.mkdir()
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1');env.pop('CUDA_FORCE_PTX_JIT',None)
assert monitored_run([str(exe),str(folder),'smoke'],prefix,env,180)
log=prefix.with_suffix('.log').read_text();assert 'READY_SINGLE_CHECK_ALL_PASS' in log
records=[json.loads(s) for s in log.splitlines() if s.startswith('{')];assert len(records)==2
row=dict(key=prefix.name,arm='phase_stable',mode='smoke',ordinary_launches=2,records=records)
configs,hashes=inspect_run(row)
(OUT/'ready_phase_smoke_result.json').write_text(json.dumps(dict(status='PASS complete outputs for both states',
    ordinary_launches=2,configs=configs,raw_sha256=hashes,records=records,
    full_FA_timing_used=False,new_latency_accepted=False),indent=2)+'\n')
print('READY_PHASE_SMOKE_PASS',flush=True)
