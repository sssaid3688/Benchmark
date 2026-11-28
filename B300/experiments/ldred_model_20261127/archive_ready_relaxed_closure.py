"""Archive exact CPU proof inputs/outputs before updating the current report."""
from pathlib import Path
import hashlib
import json
import zipfile

p = Path(__file__).resolve().parent
sha = lambda b: hashlib.sha256(b).hexdigest()
audit = json.loads((p/'pipeline_ready_relaxed_fixed_point_audit.json').read_text())
assert audit['selected_operator_fixed_point'] and audit['maximum_excess_cycles'] == 0
names = [
    'extend_ready_relaxed_closure.py', 'audit_ready_relaxed_fixed_point.py',
    'archive_ready_relaxed_closure.py', 'audit_closure_fixed_point.py',
    'pipeline_ready_relaxed_round1.json', 'pipeline_ready_relaxed_round2.json',
    'pipeline_ready_relaxed_round3.json', 'pipeline_ready_relaxed_round4.json',
    'pipeline_ready_relaxed_summary.json', 'pipeline_ready_relaxed_extension_summary.json',
    'pipeline_ready_relaxed_fixed_point_audit.json', 'pipeline_cycle_bound.py',
    'pipeline_energetic_closure.py', 'pipeline_energetic_windows.py',
    'pipeline_modulo_solver.py', 'extend_pipeline_energetic_closure.py',
    'pipeline_resource_window_cuts.py', 'pipeline_issue_solver.py',
    'dependency_model.py', 'sass_schedule.py', 'ldred32.sass',
    'issue_resource_bound.json', 'pipeline_energetic_structural.json',
    'ceiling_comparison.py', 'ceiling_comparison_ready_relaxed.py',
    'ceiling_comparison.json', 'THEORETICAL_CEILING.md', 'write_ready_corrected_report.py',
    'ready_revision_checkpoint_commit.json', 'followup_ready_revision_20261128_manifest.json',
    'READY_SINGLE_CHECK_NEXT.md',
]
items = {name:(p/name).read_bytes() for name in names}
dest = p/'ready_relaxed_closure_raw.zip'
assert not dest.exists()
with zipfile.ZipFile(dest,'x',compression=zipfile.ZIP_DEFLATED) as z:
    for name,raw in items.items():
        z.writestr(name,raw)
with zipfile.ZipFile(dest) as z:
    assert set(z.namelist()) == set(items)
    for name,raw in items.items():
        assert z.read(name) == raw
result = dict(status='PASS', archive=dest.name, bytes=dest.stat().st_size,
              sha256=sha(dest.read_bytes()), files={n:sha(raw) for n,raw in items.items()},
              all_entries_verified=True, original_bytes_before_current_report_integration=True,
              GPU_experiments_started=False, full_FA_timing_used=False)
(p/'ready_relaxed_closure_raw_manifest.json').write_text(
    json.dumps(result,indent=2)+'\n', encoding='utf-8', newline='\n')
print(json.dumps({k:v for k,v in result.items() if k!='files'},indent=2))
