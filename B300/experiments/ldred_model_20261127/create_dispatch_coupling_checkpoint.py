"""Create explicit checkpoint helpers from the verified previous mechanics."""
from pathlib import Path
p=Path(__file__).resolve().parent
s=(p/'package_fp8_dispatch_results.py').read_text()
s=s.replace('fp8_dispatch_results','dispatch_coupling')
s=s.replace("['dispatch_coupling_raw_manifest.json','pipeline_resource_windows_raw_manifest.json']",
            "['dispatch_coupling_gpu_raw_manifest.json','dispatch_coupling_cpu_raw_manifest.json']")
start=s.index('extras=[');end=s.index('\ndocs=',start)
s=s[:start]+'''extras=['CONTINUATION.md','THEORETICAL_CEILING.md','PIPELINE_RESOURCE_WINDOWS.md','FP8_DISPATCH_RESULTS.md',
        'DISPATCH_COUPLING_AND_FIXED_POINT.md','dispatch_yield_candidate.py','ceiling_comparison.py','ceiling_comparison.json',
        'verify_dispatch_coupling_archive.py','dispatch_coupling_local_verification.json',
        'create_dispatch_coupling_checkpoint.py','package_dispatch_coupling.py','commit_dispatch_coupling.py','backup_dispatch_coupling.py']'''+s[end:]
s=s.replace('450 GPU controls and inductive theoretical resource-window certificates verified',
            '234 GPU coupling controls and independent fixed-point/rejected-policy proofs verified')
f=p/'package_dispatch_coupling.py';assert not f.exists();compile(s,str(f),'exec');f.write_text(s)
s=(p/'commit_fp8_dispatch_results.py').read_text().replace('fp8_dispatch_results','dispatch_coupling')
s=s.replace('ddea0bcd47ba88b69afef1712246995d46756539','ff4a9cdf15a4e37943b143a5318ba34339ce8c63')
s=s.replace('Validate source and yield controls; strengthen causal resource bound',
            'Verify yield-reuse coupling and resource-window fixed point')
anchor="assert [(r['h'],r['s'],r['observed_pflops'])"
at=s.index(anchor)
s=s[:at]+'''for key in ('conditional_combined_bound_cycles','same_clock_dense_peak_fraction_at_most',
            'nominal_4_5_pflops_normalized_ceiling','ceiling_at_2032_mhz_pflops'):
    assert old['model'][key]==new['model'][key]
assert old['main_performance_comparison']==new['main_performance_comparison']
assert old['base_clock_diagnostic']==new['base_clock_diagnostic']
assert new['model']['next_cycle_only_yield_model_rejected']
assert new['model']['causal_resource_window_selected_operator_fixed_point']
'''+s[at:]
s=s.replace('observed_FA_data_unchanged=True,','observed_FA_data_unchanged=True,numeric_model_unchanged=True,')
f=p/'commit_dispatch_coupling.py';assert not f.exists();compile(s,str(f),'exec');f.write_text(s)
s=(p/'backup_fp8_dispatch_results.py').read_text().replace('fp8_dispatch_results','dispatch_coupling')
f=p/'backup_dispatch_coupling.py';assert not f.exists();compile(s,str(f),'exec');f.write_text(s)
print('CREATED_EXPLICIT_DISPATCH_COUPLING_CHECKPOINT_HELPERS')
