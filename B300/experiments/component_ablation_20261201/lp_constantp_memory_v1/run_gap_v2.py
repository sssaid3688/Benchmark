"""Read ordinary memory counters for the unchanged, audited local-scale control."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys

H=Path(__file__).resolve().parent;P=H.parent;B=P/'lp_stats_wait_cpu_v1'
sys.path.insert(0,str(P))
from run_lp_ncu_single import MEMORY_GROUPS,available_metrics,NCU,REPO
from run_lp_sw32_runtime import ncu_audit
from prepare_recompiled_corr_policy import parse_sections
from extract_lp_ncu_cubin import extract

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p,x):p.write_text(json.dumps(x,indent=2)+'\n')

def capture(group,q,attempt):
    args=argparse.Namespace(metric_pack='memory',memory_group=group,ncu=NCU)
    metrics,availability=available_metrics(args)
    assert metrics==MEMORY_GROUPS[group] and not availability['missing_or_unverified']
    gate=json.loads((B/'smoke_v1/gate.json').read_text())
    identity=json.loads((B/'identity_control_v1/result.json').read_text())
    assert gate['status']=='PASS_STATS_WAIT_ALL_SHAPES_AND_STATIC_GATE'
    assert identity['status']=='PASS_STATS_WAIT_IDENTITY' and identity['provenance']==gate['provenance']
    assert identity['actual_full_function_bytes_match'] and identity['selected_source_matches']
    assert sha(Path(identity['ncu_report']))==identity['report_sha256']
    assert sha(B/'run.py')=='05cccd9e22111ee35350c2c3161f5298de41e299056f02ce6cbc68b706551168'
    assert sha(P/'run_lp_ncu_single.py')=='69bff704016342c9c455efee627dfb6012bf9d2ed3548a1fadf25c5818297f72'
    out=H/f'{group}_{q}_gap{attempt}';assert not out.exists();out.mkdir(parents=True);args.out_dir=out
    prefix=out/'profile/capture'
    cmd=[NCU,'--config-file','off','--clock-control','none','--cache-control','none','--profile-from-start','off',
         '--replay-mode','kernel','--kernel-name-base','demangled','--kernel-name','regex:.*FlashAttentionForwardSm100.*',
         '--launch-count','1','--metrics',','.join(metrics),'--export',str(prefix),
         str(REPO/'.venv-cu13/bin/python'),'-u',str(B/'run.py'),'--worker','--phase','perf','--arm','control',
         '--sequence',str(q),'--out-dir',str(out/'worker')]
    record=dict(status='STARTING',shape=[1,40,q,128],memory_group=group,provenance=gate['provenance'],
        wrapper_sha256=sha(Path(__file__)),availability=availability,command=cmd,correct_FA_claim=False,
        timing='NCU replay diagnostic; separate NSYS is the performance result',clock_control='none',cache_control='none')
    save(out/'status.json',record)
    try:
        sys.path.insert(0,str(P.parent/'ldred_model_20261127'))
        from resident_gap import monitored
        env=dict(os.environ)
        for k in ('PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT'):env.pop(k,None)
        log,obs=monitored(cmd,out/'profile',env,120,1500)
        worker=json.loads((out/'worker/run.json').read_text())
        assert worker['status']=='CAPTURE_COMPLETE' and worker['warmup']==10 and worker['captured_calls']==2
        assert worker['finite'] and worker['repeat_bitwise_equal'] and worker['control_bitwise_equal'] and worker['post_capture_same']
        assert worker['provenance']==gate['provenance']
        assert worker['compiled_cubin_sha256']==gate['compiled_cubin_sha256']['control']['8193']
        raw,_=extract((out/'worker/selected.o').read_bytes());assert raw==(out/'worker/selected.cubin').read_bytes()
        assert hashlib.sha256(raw).hexdigest()==worker['selected_cubin_sha256']
        body=parse_sections((out/'worker/selected.sass').read_text())[worker['function']]
        values,units=ncu_audit(args,prefix,body,record)
        assert all(m in values and math.isfinite(float(values[m].replace(',',''))) for m in metrics)
        passes=int(values['profiler__replayer_passes'].replace(',',''));assert 1<=passes<=5
        assert int(values['launch__grid_size'])==148 and int(values['launch__block_size'])==512 and int(values['launch__sm_count'])==148
        record.update(status='PASS_CONSTANTP_MEMORY_CAPTURE',metrics={m:values[m] for m in metrics},units={m:units[m] for m in metrics},
            replay_passes=passes,observation=obs,eligible=set(obs['labels'])=={'NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES'} and len(obs['configured_clock_power'])==1,
            worker_json_sha256=sha(out/'worker/run.json'),log_sha256=sha(log),selected_cubin_sha256=worker['selected_cubin_sha256'],
            caveat='No source change or timer; one selected launch with replay. Sampled activity is not proof of GPU exclusivity.')
        save(out/'result.json',record)
        print(json.dumps(dict(status=record['status'],shape=record['shape'],group=group,eligible=record['eligible'],passes=passes)),flush=True)
    except BaseException as error:
        record.update(status='STOPPED_RETAINED',error=repr(error));raise
    finally:save(out/'status.json',record)

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--run',action='store_true');ap.add_argument('--sequence',type=int,choices=(170100,510300),required=True);ap.add_argument('--group',choices=('traffic','smem'),required=True);ap.add_argument('--attempt',type=int,choices=range(1,10),default=1);a=ap.parse_args()
    if not a.run:
        print(json.dumps(dict(GPU_launches=0,shapes=[[1,40,s,128] for s in (170100,510300)],groups=MEMORY_GROUPS)));return
    capture(a.group,a.sequence,a.attempt)

if __name__=='__main__':main()
