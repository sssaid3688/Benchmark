"""Preserve the single externally interrupted oracle attempt; no GPU launch."""
import hashlib,json,time
from pathlib import Path
P=Path(__file__).resolve().parent
out=P/'softmax_bypass_runs';stem='oracle_random_q129_softmax_bypass'
files=sorted(out.glob(stem+'.*'))
assert {f.name[len(stem):] for f in files}=={'.launch.json','.log','.settling.json','.telemetry.jsonl'}
states=[json.loads(line) for line in (out/(stem+'.telemetry.jsonl')).read_text().splitlines()]
assert any(any('2783123' in x and 'freq_bench' in x for x in s['foreign']) for s in states)
assert '[OUTPUT_DIGEST]' not in (out/(stem+'.log')).read_text()
dest=out/'interrupted_oracle_external_freq_20261201';assert not dest.exists();dest.mkdir()
rows=[]
for f in files:
    rows.append(dict(name=f.name,size=f.stat().st_size,sha256=hashlib.sha256(f.read_bytes()).hexdigest()))
    f.rename(dest/f.name)
(dest/'quarantine_manifest.json').write_text(json.dumps(dict(time=time.time(),files=rows,
    status='INTERRUPTED_BY_EXTERNAL_GPU_TASK_NOT_VALID_DATA',foreign_pid=2783123,
    foreign_command='./build/freq_bench',reason='Own process group stopped by watchdog at first foreign observation',
    exit_status_recorded=False,outputs_exported=False,
    next_action='Fresh attempt allowed only after external sequence ends; old logs retained here, valid oneadd dump remains reusable'),indent=2)+'\n')
identity=P/'p32_runner_identity.json'
if identity.exists():
    data=json.loads(identity.read_text());assert data['pid']==2661398
    assert (P/'p32_external_clock_task_stop.json').exists() and not (P/'p32_runs.json').exists()
    backup=P/'p32_runner_identity.before_external_wait_stop.json';assert not backup.exists();identity.rename(backup)
print('FAILED_ATTEMPT_PRESERVED',dest)
