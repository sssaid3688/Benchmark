"""Commit explicit verified evidence only, leaving unrelated cutlass untouched."""
from pathlib import Path
import hashlib,json,subprocess,zipfile
root=Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model');p=root/'B300/experiments/ldred_model_20261127'
git=lambda *a:subprocess.check_output(['git',*a],cwd=root,text=True).strip()
parent='ff4a9cdf15a4e37943b143a5318ba34339ce8c63'
assert git('rev-parse','HEAD')==parent and git('branch','--show-current')=='b300-fa-ldred-model-20261127'
assert not git('diff','--cached','--name-only') and git('status','--short','--untracked-files=no')=='T cutlass'
old=json.loads((p/'ceiling_comparison.json').read_text())
with zipfile.ZipFile(p/'dispatch_coupling_text_transfer.zip') as z:
    mf='dispatch_coupling_followup_manifest.json';m=json.loads(z.read(mf));expected={r['name']:r for r in m['files']}
    assert len(z.namelist())==len(set(z.namelist())) and set(z.namelist())==set(expected)|{mf}
    for name in z.namelist():
        assert Path(name).name==name and '/' not in name and '\\' not in name
        b=z.read(name)
        if name!=mf:assert len(b)==expected[name]['bytes'] and hashlib.sha256(b).hexdigest()==expected[name]['sha256']
        if name.endswith('.py'):compile(b,name,'exec')
    for name in z.namelist():(p/name).write_bytes(z.read(name))
new=json.loads((p/'ceiling_comparison.json').read_text());cert=json.loads((p/'pipeline_resource_window_certificate.json').read_text())
assert not new['model']['measured_fa_inputs_used_for_model'] and not cert['full_FA_timing_used']
assert new['model']['causal_resource_window_recurrence_cycles']==cert['conditional_recurrence_cycles']
assert new['model']['conditional_combined_bound_cycles']==max(old['model']['conditional_combined_bound_cycles'],cert['conditional_recurrence_cycles'])
for key in ('conditional_combined_bound_cycles','same_clock_dense_peak_fraction_at_most',
            'nominal_4_5_pflops_normalized_ceiling','ceiling_at_2032_mhz_pflops'):
    assert old['model'][key]==new['model'][key]
assert old['main_performance_comparison']==new['main_performance_comparison']
assert old['base_clock_diagnostic']==new['base_clock_diagnostic']
assert new['model']['next_cycle_only_yield_model_rejected']
assert new['model']['causal_resource_window_selected_operator_fixed_point']
assert [(r['h'],r['s'],r['observed_pflops']) for r in old['main_performance_comparison']]==[(r['h'],r['s'],r['observed_pflops']) for r in new['main_performance_comparison']]
for key in ('observed_best_ms','observed_pflops','observed_mhz_range'):
    assert old['base_clock_diagnostic'][key]==new['base_clock_diagnostic'][key]
paths=[str((p/n).relative_to(root)) for n in sorted(set(expected)|{mf})]
subprocess.run(['git','add','-f','--',*paths],cwd=root,check=True)
changed=set(git('diff','--cached','--name-only').splitlines());assert changed and changed<=set(paths)
subprocess.run(['git','diff','--cached','--check'],cwd=root,check=True)
print(git('diff','--cached','--shortstat'),flush=True)
r=subprocess.run(['git','-c','user.name=sssaid3688','-c','user.email=2783410803@qq.com','commit','-m',
                  'Verify yield-reuse coupling and resource-window fixed point'],cwd=root,text=True,capture_output=True)
r.check_returncode();print(r.stdout.splitlines()[0],flush=True)
record=dict(commit=git('rev-parse','HEAD'),parent=parent,branch=git('branch','--show-current'),
            files=git('diff-tree','--no-commit-id','--name-only','-r','HEAD').splitlines(),canonical_files_verified=len(expected),
            diff_check='PASS',old_bound_cycles=old['model']['conditional_combined_bound_cycles'],
            new_bound_cycles=new['model']['conditional_combined_bound_cycles'],observed_FA_data_unchanged=True,numeric_model_unchanged=True,
            goal_complete=False,remaining_tracked_status=git('status','--short','--untracked-files=no'))
(p/'dispatch_coupling_followup_commit.json').write_text(json.dumps(record,indent=2)+'\n')
print(json.dumps({k:v for k,v in record.items() if k!='files'}),flush=True)
