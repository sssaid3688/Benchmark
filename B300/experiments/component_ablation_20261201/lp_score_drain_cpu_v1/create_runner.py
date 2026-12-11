"""Derive a separate runner from the frozen, previously audited wait runner."""
import ast
import hashlib
import json
from pathlib import Path
import shutil

H=Path(__file__).resolve().parent;P=H.parent
base=P/'lp_stats_wait_cpu_v1/run.py'
assert hashlib.sha256(base.read_bytes()).hexdigest()=='05cccd9e22111ee35350c2c3161f5298de41e299056f02ce6cbc68b706551168'
s=base.read_text()
doc_end=s.index('"""',3)+3
s='"""Independent score-drain notification experiment; no GPU work without --run/--worker."""'+s[doc_end:]
for old,new in [
    ('SHAPES=(127,129,257,8193)','SHAPES=(127,129,257,8065,8193)'),
    ('skip_interior_wait','skip_steady_drain'),
    ('PASS_STATS_WAIT','PASS_SCORE_DRAIN'),
    ('from run_own_h40_opportunistic import monitored','from resident_gap import monitored'),
    ("set(obs['labels'])=={'NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_PROFILED_PROCESS','CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES'} and not obs.get('boundary_query_foreign',[])","set(obs['labels'])=={'NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES'} and len(obs['configured_clock_power'])==1"),
    ("Only interior stats-empty acquire is conditional; first/last/releases/phase preserved. Source recompilation changes scheduling. This is a dependency ablation, not an instruction latency.","Only steady score-drain notifications are removed in matched producer/consumer pairs. First score readers, persistent boundary, all fences and other waits remain. Source recompilation also changes scheduling."),
    ("helpers={n:sha((P/n).read_bytes()) for n in ('run_lp_sw32_runtime.py','run_own_h40_opportunistic.py','extract_lp_ncu_cubin.py')}","resident_monitor_sha256=sha((HERE/'resident_gap.py').read_bytes()),helpers={n:sha((P/n).read_bytes()) for n in ('run_lp_sw32_runtime.py','idle_resident_monitor.py','extract_lp_ncu_cubin.py')}")
]:
    assert old in s,old
    s=s.replace(old,new)
anchor="        g=dict(status='PASS_SCORE_DRAIN_ALL_SHAPES_AND_STATIC_GATE'"
assert s.count(anchor)==1
s=s.replace(anchor,"        assert all(compiled[arm]['8065']==compiled[arm]['8193'] for arm in ARMS)\n"+anchor)
ast.parse(s)
target=H/'run.py';assert not target.exists();target.write_text(s)
shutil.copyfile(P/'lp_constantp_memory_v1/resident_gap.py',H/'resident_gap.py')
manifest=dict(parent_sha256=hashlib.sha256(base.read_bytes()).hexdigest(),driver_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),monitor_sha256=hashlib.sha256((H/'resident_gap.py').read_bytes()).hexdigest())
(H/'runner_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
print(json.dumps(manifest))
