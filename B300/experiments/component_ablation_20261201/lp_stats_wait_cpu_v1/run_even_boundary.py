"""Supplement frozen runner with N=64 persistent nonaligned smoke, no timing claim."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

H=Path(__file__).resolve().parent
P=H.parent
sys.path.insert(0,str(H));sys.path.insert(0,str(P))
spec=importlib.util.spec_from_file_location('frozen_wait_runner',H/'run.py')
frozen=importlib.util.module_from_spec(spec);spec.loader.exec_module(frozen)

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--run',action='store_true');ap.add_argument('--worker',action='store_true')
    ap.add_argument('--arm',choices=frozen.ARMS,default='control');ap.add_argument('--seed',type=int,choices=(0,1,13),default=0);ap.add_argument('--out-dir',type=Path,required=True)
    ap.add_argument('--control-object',type=Path);a=ap.parse_args()
    assert frozen.sha((H/'run.py').read_bytes())=='05cccd9e22111ee35350c2c3161f5298de41e299056f02ce6cbc68b706551168'
    if not(a.run or a.worker):print('PLAN_ONLY: N=64, S=8065, three seeds, 20 repetitions');return
    if a.worker:
        opts=argparse.Namespace(phase='smoke',arm=a.arm,sequence=8065,seed=a.seed,out_dir=a.out_dir,control_object=a.control_object,
            overlay=H/'overlay_v1',repo=frozen.REPO,smoke_gate=H/'smoke_v1/gate.json')
        frozen.worker(opts);return
    gate=json.loads((H/'smoke_v1/gate.json').read_text());assert gate['status']=='PASS_STATS_WAIT_ALL_SHAPES_AND_STATIC_GATE'
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    sys.path.insert(0,str(P.parent/'ldred_model_20261127'));from run_own_h40_opportunistic import monitored
    runs=[]
    for seed in (0,1,13):
        control=a.out_dir/f'control_seed{seed}/worker/selected.o'
        for arm in frozen.ARMS:
            out=a.out_dir/f'{arm}_seed{seed}';out.mkdir()
            cmd=[str(frozen.REPO/'.venv-cu13/bin/python'),'-u',str(Path(__file__).resolve()),'--worker','--arm',arm,'--seed',str(seed),'--out-dir',str(out/'worker')]
            if arm!='control':cmd+=['--control-object',str(control)]
            env=dict(os.environ)
            for k in ('PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT'):env.pop(k,None)
            log,obs=monitored(cmd,out/'profile',env,120,240)
            f=out/'worker/run.json';r=json.loads(f.read_text())
            assert r['status']=='PASS_STATS_WAIT_SHAPE_OUTPUT' and r['repeat_stress_calls']==20
            assert r['finite'] and r['repeat_bitwise_equal'] and r['control_bitwise_equal']
            assert r['compiled_cubin_sha256']==gate['compiled_cubin_sha256'][arm]['8193']
            runs.append(dict(arm=arm,seed=seed,path=str(f),sha256=frozen.sha(f.read_bytes()),compiled_cubin_sha256=r['compiled_cubin_sha256'],output_digest=r['output_digest'],inputs=r['inputs'],observation=obs))
            frozen.save(out/'result.json',dict(status='PASS_EVEN_N_BOUNDARY_OUTPUT',worker=r,observation=obs,wrapper_sha256=frozen.sha(Path(__file__).read_bytes())))
            print(json.dumps(dict(status='PASS_EVEN_N_BOUNDARY_OUTPUT',arm=arm,seed=seed)),flush=True)
    for seed in (0,1,13):
        pair=[r for r in runs if r['seed']==seed];assert pair[0]['inputs']==pair[1]['inputs'] and pair[0]['output_digest']==pair[1]['output_digest']
    result=dict(status='PASS_PERSISTENT_EVEN_N_BOUNDARY',shape=[1,40,8065,128],KV_blocks=64,logical_double_Q_tiles=1280,
                compiled_full_cubin_matches_q8193=True,repeat_calls_per_arm_seed=20,seeds=[0,1,13],runs=runs,
                driver_sha256=frozen.sha((H/'run.py').read_bytes()),wrapper_sha256=frozen.sha(Path(__file__).read_bytes()),
                caveat='Diagnostic output identity and stress check; not correct FA accuracy or a performance measurement.')
    frozen.save(a.out_dir/'gate.json',result);print(result['status'],flush=True)

if __name__=='__main__':main()
