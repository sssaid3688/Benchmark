"""Derive frozen experiment driver; preserve all existing evidence gates."""
import ast
import hashlib
import json
from pathlib import Path
import shutil
H=Path(__file__).resolve().parent;P=H.parent
base=P/'lp_score_drain_cpu_v1/run.py'
assert hashlib.sha256(base.read_bytes()).hexdigest()=='71332f8868472f1697563a992ca3e8b8f5181d5728d36b1770e91661cc6eea6b'
s=base.read_text()
for old,new in [
 ('Independent score-drain notification experiment','Independent QK0 completion-wait placement experiment'),
 ('skip_steady_drain','defer_qk0_wait'),('PASS_SCORE_DRAIN','PASS_MMA_WAIT'),
 ('Only steady score-drain notifications are removed in matched producer/consumer pairs. First score readers, persistent boundary, all fences and other waits remain. Source recompilation also changes scheduling.',
  'Only the steady QK0 observer wait moves from before PV1 to after PV1 and before QK1. All named notifications, both full waits, commits, phase flips, TMA releases and math are retained. Source recompilation may change scheduling.')
]:
 assert old in s,old;s=s.replace(old,new)
ast.parse(s)
target=H/'run.py';assert not target.exists();target.write_text(s)
shutil.copyfile(P/'lp_score_drain_cpu_v1/resident_gap.py',H/'resident_gap.py')
m=dict(parent_sha256=hashlib.sha256(base.read_bytes()).hexdigest(),driver_sha256=hashlib.sha256(target.read_bytes()).hexdigest(),monitor_sha256=hashlib.sha256((H/'resident_gap.py').read_bytes()).hexdigest())
(H/'runner_manifest.json').write_text(json.dumps(m,indent=2)+'\n');print(json.dumps(m))
