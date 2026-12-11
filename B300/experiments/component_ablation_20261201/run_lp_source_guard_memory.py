"""Independent ordinary memory counters using frozen source-guard perf worker.

No timers or clock changes. Default prints a plan; --run is root-scheduled.
"""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys

from prepare_lp_sw32_overlay import sha,save
from run_lp_source_guard_policy import catalog,gate,P,REPO,NCU,PARENTS,POLICIES
from run_lp_sw32_runtime import ncu_audit
from run_lp_ncu_single import MEMORY_GROUPS,available_metrics
from run_combo_counters import integer

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',action='store_true');p.add_argument('--check-only',action='store_true')
    p.add_argument('--parent-arm',choices=PARENTS,default='oneadd_keep_loads');p.add_argument('--policy',choices=POLICIES,default='skip')
    p.add_argument('--sequence',type=int,choices=(170100,510300),required=True);p.add_argument('--memory-group',choices=tuple(MEMORY_GROUPS),required=True)
    p.add_argument('--artifacts',type=Path,default=P/'lp_source_guard_artifacts_v1');p.add_argument('--repo',type=Path,default=REPO)
    p.add_argument('--smoke-gate',type=Path);p.add_argument('--identity-gate',type=Path);p.add_argument('--out-dir',type=Path,required=True)
    p.add_argument('--ncu',default=NCU);p.add_argument('--timeout',type=float,default=1500);p.add_argument('--gap-timeout',type=float,default=60)
    a=p.parse_args();assert not(a.run and a.check_only);assert 0<a.timeout<=1800 and 0<a.gap_timeout<=120
    if a.smoke_gate is None:a.smoke_gate=P/f'lp_source_guard_smoke_{a.parent_arm}_{a.policy}_v1/smoke.json'
    if a.identity_gate is None:a.identity_gate=P/f'lp_source_guard_identity_{a.parent_arm}_{a.policy}_v1/identity.json'
    plan=dict(parent_arm=a.parent_arm,policy=a.policy,shape=[1,40,a.sequence,128],memory_group=a.memory_group,metrics=MEMORY_GROUPS[a.memory_group],warmup=10,
        worker_calls_in_capture=2,NCU_selected_launches=1,clock_control='none',pipeline_boost_state='omitted',globaltimer=False,
        worker='run_lp_source_guard_policy.py --worker --phase perf',original_worker_unchanged=True,timing='NCU diagnostic; use separate NSYS for timing')
    if not a.run and not a.check_only:print(json.dumps(dict(status='PLAN_ONLY_NO_GPU',**plan),indent=2));return
    a.metric_pack='memory';metrics,availability=available_metrics(a);assert metrics==MEMORY_GROUPS[a.memory_group],availability
    m,overlay,root,prior,parent,value,body,prov=catalog(a)
    smoke=gate(a.smoke_gate,'PASS_SOURCE_GUARD_POLICY_SMOKE',prov)
    identity=gate(a.identity_gate,'PASS_SOURCE_GUARD_EXACT_LOADED_IDENTITY',prov)
    if a.check_only:print(json.dumps(dict(status='CPU_METRICS_AND_SOURCE_POLICY_GATES_PASS',plan=plan,availability=availability,provenance=prov,smoke=smoke,identity=identity,GPU_launches=0),indent=2));return
    assert sys.platform.startswith('linux') and not a.out_dir.exists();a.out_dir.mkdir(parents=True);a.out_dir=a.out_dir.resolve()
    sys.path.insert(0,str(P.parent/'ldred_model_20261127'));from run_own_h40_opportunistic import monitored
    prefix=a.out_dir/'profile/capture'
    command=[a.ncu,'--config-file','off','--clock-control','none','--cache-control','none','--profile-from-start','off','--replay-mode','kernel','--kernel-name-base','demangled',
        '--kernel-name','regex:.*FlashAttentionForwardSm100.*','--launch-count','1','--metrics',','.join(metrics),'--export',str(prefix),
        str(a.repo/'.venv-cu13/bin/python'),'-u',str(P/'run_lp_source_guard_policy.py'),'--worker','--phase','perf','--parent-arm',a.parent_arm,'--policy',a.policy,
        '--sequence',str(a.sequence),'--repo',str(a.repo),'--artifacts',str(a.artifacts.resolve()),'--smoke-gate',str(a.smoke_gate.resolve()),'--identity-gate',str(a.identity_gate.resolve()),'--out-dir',str(a.out_dir/'worker')]
    record=dict(status='STARTING',plan=plan,availability=availability,provenance=prov,wrapper_sha256=sha(Path(__file__).read_bytes()),smoke_gate=smoke,identity_gate=identity,command=command)
    save(a.out_dir/'status.json',record)
    try:
        env=dict(os.environ)
        for key in ('PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT'):env.pop(key,None)
        log,obs=monitored(command,a.out_dir/'profile',env,a.gap_timeout,a.timeout)
        worker=json.loads((a.out_dir/'worker/run.json').read_text())
        assert worker['provenance']==prov and worker['status']=='CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT'
        assert worker['captured_forward_calls']==2 and worker['warmup']==10 and worker['post_capture_finite'] and worker['post_capture_same_as_setup']
        values,units=ncu_audit(a,prefix,body,record)
        assert all(x in values and math.isfinite(float(values[x].replace(',',''))) for x in metrics)
        passes=integer(values['profiler__replayer_passes']);assert 1<=passes<=5
        duration=float(values['gpu__time_duration.sum'].replace(',',''))*{'ns':1e-9,'nsecond':1e-9,'us':1e-6,'usecond':1e-6,'second':1.}[units['gpu__time_duration.sum']]
        record.update(status='RECORDED_EXACT_SOURCE_GUARD_MEMORY',metrics={x:values[x] for x in metrics},units={x:units[x] for x in metrics},replay_passes=passes,observation=obs,
            eligible_for_observed_gap_comparison=set(obs['labels'])=={'NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_PROFILED_PROCESS','CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES'} and not obs.get('boundary_query_foreign',[]),
            worker_json_sha256=sha((a.out_dir/'worker/run.json').read_bytes()),log_sha256=sha(log.read_bytes()),average_SM_cycles_over_duration_MHz=float(values['sm__cycles_elapsed.avg'].replace(',',''))/duration/1e6,
            limitations='One NCU-selected launch with replay; activity and wavefront counts are not automatically exclusive service cycles. Whole-process telemetry is not proof of kernel exclusivity.')
        save(a.out_dir/'result.json',record);print(json.dumps(dict(status=record['status'],group=a.memory_group,parent_arm=a.parent_arm,policy=a.policy,sequence=a.sequence)),flush=True)
    except BaseException as error:record.update(status='STOPPED_RETAINED_EVIDENCE',error=repr(error));raise
    finally:save(a.out_dir/'status.json',record)

if __name__=='__main__':main()
