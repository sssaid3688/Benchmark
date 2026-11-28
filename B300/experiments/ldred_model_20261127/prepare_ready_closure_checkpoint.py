"""Explicit owned-path upload for the independently audited CPU extension."""
from pathlib import Path
import hashlib
import io
import json
import tarfile

p = Path(__file__).resolve().parent
sha = lambda b: hashlib.sha256(b).hexdigest()
prefix = 'B300/experiments/ldred_model_20261127/'
parent = json.loads((p/'ready_revision_checkpoint_commit.json').read_text())
assert parent['status'] == 'PASS'
integration = json.loads((p/'ready_relaxed_closure_integration.json').read_text())
assert integration['status'] == 'PASS'
names = [
    'CONTINUATION.md', 'THEORETICAL_CEILING.md', 'READY_RELAXED_FIXED_POINT.md',
    'READY_SINGLE_CHECK_NEXT.md', 'extend_ready_relaxed_closure.py',
    'audit_ready_relaxed_fixed_point.py', 'archive_ready_relaxed_closure.py',
    'integrate_ready_relaxed_closure.py', 'prepare_ready_closure_checkpoint.py',
    'pipeline_ready_relaxed_round3.json', 'pipeline_ready_relaxed_round4.json',
    'pipeline_ready_relaxed_extension_summary.json', 'pipeline_ready_relaxed_fixed_point_audit.json',
    'ready_relaxed_closure_raw_manifest.json', 'ready_relaxed_closure_integration.json',
    'ceiling_comparison_ready_relaxed.py', 'ceiling_comparison.json', 'write_ready_corrected_report.py',
    'backup_ready_revision_checkpoint.py', 'followup_ready_revision_20261128_manifest.json',
    'ready_revision_checkpoint_commit.json',
]
items = {name:(p/name).read_bytes() for name in names}
plan = dict(parent=parent['commit'], files={prefix+n:sha(b) for n,b in items.items()},
            remote_performance_sha256=parent['unchanged_performance_sha256'],
            local_performance_sha256=integration['performance_sources_unchanged'],
            raw_archive=dict(name=integration['raw_archive'],sha256=integration['raw_sha256']),
            theoretical_bound_cycles=786, no_GPU_experiment_started=True)
out = p/'ready_closure_checkpoint_plan.json'
assert not out.exists()
out.write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8',newline='\n')
items[out.name] = out.read_bytes()
items[plan['raw_archive']['name']] = (p/plan['raw_archive']['name']).read_bytes()
assert sha(items[plan['raw_archive']['name']]) == plan['raw_archive']['sha256']
dest = p/'ready_closure_checkpoint_upload.tar.gz'
assert not dest.exists()
with tarfile.open(dest,'x:gz') as t:
    for name,raw in items.items():
        info=tarfile.TarInfo(name);info.size=len(raw);info.mode=0o644
        t.addfile(info,io.BytesIO(raw))
with tarfile.open(dest,'r:gz') as t:
    assert set(t.getnames()) == set(items)
    for name,raw in items.items():
        assert t.extractfile(name).read() == raw
print(json.dumps(dict(status='PASS',files=len(plan['files']),archive=dest.name,
                      bytes=dest.stat().st_size,sha256=sha(dest.read_bytes())),indent=2))
