"""Verify explicit text transfer and commit only this follow-up's owned paths."""
from pathlib import Path
import hashlib, json, subprocess, zipfile
root = Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model')
p = root / 'B300/experiments/ldred_model_20261127'
git = lambda *args: subprocess.check_output(['git', *args], cwd=root, text=True).strip()
parent = 'f4e6c43c649f8fa60fa20a2eeb1a012bbb96c34f'
assert git('rev-parse', 'HEAD') == parent
assert git('branch', '--show-current') == 'b300-fa-ldred-model-20261127'
assert not git('diff', '--cached', '--name-only')
assert git('status', '--short', '--untracked-files=no').strip() == 'T cutlass'
old = json.loads((p / 'ceiling_comparison.json').read_text())
with zipfile.ZipFile(p / 'fp8_dispatch_preparation_text_transfer.zip') as z:
    mf = 'fp8_dispatch_preparation_followup_manifest.json'
    manifest = json.loads(z.read(mf))
    expected = {r['name']:r for r in manifest['files']}
    assert set(z.namelist()) == set(expected) | {mf}
    assert len(z.namelist()) == len(set(z.namelist()))
    for name in z.namelist():
        assert Path(name).name == name and '/' not in name and '\\' not in name
        b = z.read(name)
        if name != mf:
            assert len(b) == expected[name]['bytes'] and hashlib.sha256(b).hexdigest() == expected[name]['sha256']
        if name.endswith('.py'):
            compile(b, name, 'exec')
    for name in z.namelist():
        (p / name).write_bytes(z.read(name))
new = json.loads((p / 'ceiling_comparison.json').read_text())
for key in ('conditional_combined_bound_cycles', 'same_clock_dense_peak_fraction_at_most',
            'nominal_4_5_pflops_normalized_ceiling', 'ceiling_at_2032_mhz_pflops'):
    assert old['model'][key] == new['model'][key]
assert old['main_performance_comparison'] == new['main_performance_comparison']
assert old['base_clock_diagnostic'] == new['base_clock_diagnostic']
paths = [str((p / n).relative_to(root)) for n in sorted(set(expected) | {mf})]
subprocess.run(['git', 'add', '-f', '--', *paths], cwd=root, check=True)
changed = set(git('diff', '--cached', '--name-only').splitlines())
assert changed and changed <= set(paths)
subprocess.run(['git', 'diff', '--cached', '--check'], cwd=root, check=True)
print(git('diff', '--cached', '--shortstat'), flush=True)
r = subprocess.run(['git', '-c', 'user.name=sssaid3688', '-c', 'user.email=2783410803@qq.com',
                    'commit', '-m', 'Prepare source-position controls and audit raw yield polarity'],
                   cwd=root, text=True, capture_output=True)
r.check_returncode()
print(r.stdout.splitlines()[0], flush=True)
record = dict(commit=git('rev-parse', 'HEAD'), parent=parent, branch=git('branch', '--show-current'),
              files=git('diff-tree', '--no-commit-id', '--name-only', '-r', 'HEAD').splitlines(),
              canonical_files_verified=len(expected), diff_check='PASS', numeric_model_unchanged=True,
              goal_complete=False, remaining_tracked_status=git('status', '--short', '--untracked-files=no'))
(p / 'fp8_dispatch_preparation_followup_commit.json').write_text(json.dumps(record, indent=2) + '\n')
print(json.dumps({k:v for k,v in record.items() if k != 'files'}), flush=True)
