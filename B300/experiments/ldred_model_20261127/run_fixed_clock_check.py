#!/usr/bin/env python3
"""Supplementary matched-clock A/B control, separate from primary NSYS results.

NCU controls/restores clocks itself. These profiler timings must be labeled as
supplementary; they never replace the unprofiled/default-clock performance table.
Captured SM clock rates must be checked before calling the comparison matched.
"""
import json
from pathlib import Path
import subprocess
from run_ablation import OUT,BIN,ARMS,monitored_run,next_attempt

NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
status=OUT/'calibration_status.json'
assert status.exists() and json.loads(status.read_text())['state']=='done', 'Run after priority and calibration jobs finish'
file=OUT/'fixed_clock_manifest.json'
rows=json.loads(file.read_text()) if file.exists() else []
metrics=['gpu__time_duration.sum','gpc__cycles_elapsed.avg.per_second','sm__cycles_elapsed.avg']
for q in [8192,170100]:
    for sweep,arms in enumerate([ARMS,list(reversed(ARMS))]):
        for arm in arms:
            if any(r['q']==q and r['sweep']==sweep and r['arm']==arm for r in rows):continue
            stem=OUT/f'fixed_clock_q{q}_sweep{sweep}_{arm}'
            attempt=next_attempt(stem)
            while True:
                prefix=stem.with_name(stem.name+f'_try{attempt}')
                cmd=[NCU,'--clock-control','base','--pipeline-boost-state','stable','--cache-control','none',
                     '--kernel-name-base','demangled','--kernel-name','regex:Sm100FmhaFwdKernelTmaWarpspecialized',
                     '--launch-skip','10','--launch-count','10','--metrics',','.join(metrics),
                     '--force-overwrite','--export',str(prefix),str(BIN/('b300_fa_'+arm)),
                     '--b=1','--h=16',f'--q={q}',f'--k={q}','--d=128','--mask=no',
                     '--warmup_iterations=10','--iterations=10']
                if monitored_run(cmd,prefix,timeout=900):break
                attempt+=1
            with prefix.with_suffix('.csv').open('w') as out:
                subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv','--print-units','base'],stdout=out,check=True)
            row={'q':q,'h':16,'arm':arm,'sweep':sweep,'prefix':str(prefix),
                 'requested_clock_control':'base','requested_tensor_boost':'stable',
                 'timing_role':'supplementary profiler controlled-clock comparison; verify measured rates before accepting'}
            rows.append(row);file.write_text(json.dumps(rows,indent=2))
            print('CONTROL_RECORDED',json.dumps(row),flush=True)
print('FIXED_CLOCK_DONE',flush=True)
