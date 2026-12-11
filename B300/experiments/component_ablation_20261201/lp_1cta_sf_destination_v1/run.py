"""Observed-gap launcher for the independently audited single-CTA MMA benchmark."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from audit import H,sha,audit
from resident_gap import monitored

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run',action='store_true');ap.add_argument('--phase',choices=['smoke','matrix','counter'],required=True)
    ap.add_argument('--ts',type=int,choices=[0,1],default=0);ap.add_argument('--out-dir',type=Path,required=True);ap.add_argument('--sf-mode',type=int,choices=[0,1,3],default=0);a=ap.parse_args()
    if not a.run:print(vars(a));return
    static=audit();assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    if a.phase!='smoke':
        gate=json.loads((H/'smoke_v1/result.json').read_text())
        assert gate['status']=='PASS' and gate['binary_sha256']==sha(H/'mma_supply')
    cmd=[str(H/'mma_supply'),'--'+a.phase]
    if a.phase=='counter':
        metrics=['gpu__time_duration.sum','sm__cycles_elapsed.avg','sm__ops_path_tensor_op_utcqmma_src_fp8_dst_fp32_sparsity_off.sum','sm__inst_executed_pipe_tensor.sum','sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed','l1tex__data_pipe_tc_wavefronts_mem_shared_op_utccp.sum','l1tex__data_pipe_tc_wavefronts_mem_shared_op_utcmma_matrix_a.sum','l1tex__data_pipe_tc_wavefronts_mem_shared_op_utcmma_matrix_b_scope_1cta.sum']
        cmd=['/opt/nvidia/nsight-compute/2025.3.1/ncu','--config-file','off','--clock-control','none','--cache-control','none','--profile-from-start','off',
             '--replay-mode','kernel','--kernel-name-base','demangled','--kernel-name','regex:.*mma_supply.*','--launch-count','1','--metrics',','.join(metrics),
             '--export',str(a.out_dir/'profile/capture'),str(H/'mma_supply'),str(a.ts),'148','190464','32','16','1','127','1',str(a.sf_mode)]
    env=dict(os.environ)
    for k in ('PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT'):env.pop(k,None)
    log,obs=monitored(cmd,a.out_dir/'profile',env,120,600)
    rows=[json.loads(line) for line in log.read_text().splitlines() if line.startswith('{')]
    expected=384 if a.phase=='smoke' else 576 if a.phase=='matrix' else 1
    assert len(rows)==expected and all(r['output_exact'] and r['warmup']==10 for r in rows)
    assert all(r['unique_sms']==r['grid'] and len(r['cycles'])==r['grid'] and min(r['cycles'])>0 for r in rows)
    result=dict(status='PASS',phase=a.phase,binary_sha256=sha(H/'mma_supply'),build_manifest_sha256=sha(H/'build_manifest.json'),
                static_audit_sha256=sha(H/'static_audit.json'),driver_sha256=sha(Path(__file__)),monitor_sha256=sha(H/'resident_gap.py'),
                observation=obs,eligible=obs['labels']==['NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES'] and len(obs['configured_clock_power'])==1,
                log_sha256=sha(log),rows=rows)
    (a.out_dir/'result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(status=result['status'],phase=a.phase,rows=len(rows),eligible=result['eligible'])),flush=True)

if __name__=='__main__':main()
