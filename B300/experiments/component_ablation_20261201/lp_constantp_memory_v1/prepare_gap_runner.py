"""Create a new wrapper; retain the original no-resident run and failed attempt."""
import hashlib
import json
from pathlib import Path

H=Path(__file__).resolve().parent
base=(H/'run.py').read_text()
replacements={
    "def capture(group,q):":"def capture(group,q,attempt):",
    "out=H/f'{group}_{q}_v1'":"out=H/f'{group}_{q}_gap{attempt}'",
    'from run_own_h40_opportunistic import monitored':'from resident_gap import monitored',
    "set(obs['labels'])=={'NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_PROFILED_PROCESS','CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES'} and not obs.get('boundary_query_foreign',[])":"set(obs['labels'])=={'NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES'} and len(obs['configured_clock_power'])==1",
    "ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--run',action='store_true');a=ap.parse_args()":"ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--run',action='store_true');ap.add_argument('--sequence',type=int,choices=(170100,510300),required=True);ap.add_argument('--group',choices=('traffic','smem'),required=True);ap.add_argument('--attempt',type=int,choices=range(1,10),default=1);a=ap.parse_args()",
    "for q in (170100,510300):\n        for group in ('traffic','smem'):capture(group,q)\n    print('ALL_FOUR_MEMORY_CAPTURES_COMPLETE',flush=True)":"capture(a.group,a.sequence,a.attempt)"
}
for old,new in replacements.items():
    assert base.count(old)==1,old
    base=base.replace(old,new)
compile(base,'run_gap_v2.py','exec')
out=H/'run_gap_v2.py';assert not out.exists();out.write_text(base)
(H/'gap_runner_manifest.json').write_text(json.dumps(dict(original_sha256=hashlib.sha256((H/'run.py').read_bytes()).hexdigest(),new_sha256=hashlib.sha256(out.read_bytes()).hexdigest(),resident_helper_sha256=hashlib.sha256((H/'resident_gap.py').read_bytes()).hexdigest(),replacements=replacements),indent=2)+'\n')
print('CPU_GAP_RUNNER_READY_NO_GPU')
