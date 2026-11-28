"""Integrate only supported uniform checks; save exact prior current files first."""
from pathlib import Path
import hashlib,json,subprocess,sys,zipfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
uniform=json.loads((p/'pipeline_uniform_ready_extension.json').read_text())
probe=json.loads((p/'ready_result_summary.json').read_text())
assert probe['conditional_result_model_supported'] and probe['candidate_result_cycles']==uniform['uniform_ready_cycles']
assert not uniform['full_FA_timing_used'] and not uniform['old_ready61_constraints_reused']
observations=['ablation_summary.json','performance.json','fixed_clock_summary.json']
observed_hashes={n:sha((p/n).read_bytes()) for n in observations}
previous=json.loads((p/'ceiling_comparison.json').read_text())
prior_names=['ceiling_comparison.py','ceiling_comparison_ready_relaxed.py','ceiling_comparison.json',
             'controller_bound.py','controller_bound.json','write_ready_corrected_report.py','THEORETICAL_CEILING.md',
             'CONTINUATION.md','READY_SINGLE_CHECK_NEXT.md','ready_single_identifiability_review.json']
proof_names=['pipeline_uniform_ready_extension.json','extend_uniform_ready_model.py',
             'native_ready_spacing_audit.json','audit_native_ready_spacing.py',
             'ready_result_summary.json','ready_result_training_frozen.json','ready_result_plan.json',
             'pipeline_cycle_bound.py','pipeline_ready_relaxed_summary.json','pipeline_ready_relaxed_extension_summary.json',
             'pipeline_ready_relaxed_round1.json','pipeline_ready_relaxed_round2.json','pipeline_ready_relaxed_round3.json',
             'pipeline_ready_relaxed_round4.json','pipeline_ready_relaxed_fixed_point_audit.json',
             'issue_resource_bound.json','ldred32.sass','integrate_uniform_ready_result.py']
items={n:(p/n).read_bytes() for n in prior_names+proof_names}
archive=p/'uniform_ready_model_raw.zip';assert not archive.exists()
with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED) as z:
    for n,b in items.items():z.writestr(n,b)
with zipfile.ZipFile(archive) as z:
    assert set(z.namelist())==set(items)
    for n,b in items.items():assert z.read(n)==b
manifest=dict(status='PASS',archive=archive.name,bytes=archive.stat().st_size,sha256=sha(archive.read_bytes()),
              files={n:sha(b) for n,b in items.items()},all_entries_verified=True,prior_current_bytes_preserved=True)
(p/'uniform_ready_model_raw_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8',newline='\n')

def replace(s,a,b):
    assert s.count(a)==1,a
    return s.replace(a,b)

code=(p/'ceiling_comparison_ready_relaxed.py').read_text(encoding='utf-8')
code=replace(code,'flops_per_sm_tile=4*128**3;',"""uniform=json.loads((p/'pipeline_uniform_ready_extension.json').read_text())
single=json.loads((p/'ready_result_summary.json').read_text())
native_spacing=json.loads((p/'native_ready_spacing_audit.json').read_text())
assert single['conditional_result_model_supported'] and single['all_holdouts_passed']
assert not single['full_FA_timing_used'] and not uniform['full_FA_timing_used']
assert uniform['uniform_ready_cycles']==single['candidate_result_cycles']
assert len(uniform['uniform_nodes'])==native_spacing['uniform_address_nodes']==5
assert len(uniform['unknown_vector_nodes'])==native_spacing['vector_or_mixed_address_nodes']==6
assert not uniform['old_ready61_constraints_reused']
for name,digest in uniform['source_sha256'].items():assert sha((p/name).read_bytes())==digest
for ref in uniform['parents']:assert sha((p/ref['name']).read_bytes())==ref['sha256']
flops_per_sm_tile=4*128**3;""")
code=replace(code,"period=max(extension['selected_graph_cycles'],","period=max(uniform['certificate']['cycles'],")
code=replace(code,"assert period==fresh['combined_bound_cycles']","assert period==uniform['combined_bound_cycles']")
code=replace(code,"status='Current conditional optimistic bound after61-cycle calibration retraction; actual bottleneck and tightness unproved',",
                  "status='Current conditional bound with independently calibrated uniform checks; actual bottleneck and tightness unproved',")
code=replace(code,"ready_check_cycles_used=0,ready_check_status='unknown;0 is an optimistic relaxation, not an accepted measured latency',",
                  """ready_check_cycles_used=dict(uniform=uniform['uniform_ready_cycles'],vector_or_mixed=0),
    ready_check_status='Uniform ready-result calibrated under independent probe conditions; vector/mixed unknown and relaxed to0',
    uniform_ready_calibration=dict(launches=single['ordinary_launches'],formal_holdout_configurations=len(single['checks']),
        matched_native_nodes=uniform['uniform_nodes'],unknown_nodes=uniform['unknown_vector_nodes'],
        instruction_latency_scope=single['scope']),
    uniform_ready_graph_exact=uniform['certificate']['exact'],uniform_ready_graph_cycles=uniform['certificate']['cycles'],
    current_graph_resource_closure_fixed_point=False,""")
code=code.replace('fresh_resource_window_', 'zero_ready_resource_window_')
code=replace(code,"'pipeline_ready_relaxed_extension_summary.json','pipeline_ready_relaxed_fixed_point_audit.json']})",
                  "'pipeline_ready_relaxed_extension_summary.json','pipeline_ready_relaxed_fixed_point_audit.json',\n                       'pipeline_uniform_ready_extension.json','ready_result_summary.json','native_ready_spacing_audit.json']})")
code=replace(code,"'Unknown arbitration,RF contention,TMA completion and late-producer waits remain omitted.',",
                  """'Unknown arbitration,RF contention,TMA completion,vector-address check latency and late-producer waits remain omitted.',
                 'Uniform36 transfer to mixed native load and the NCU base-clock regime is conditional, not independently established.',
                 'Ready0 closure was fixed; fresh closure of the stronger uniform-ready graph has not been computed.',""")
dest=p/'ceiling_comparison_uniform_ready.py';assert not dest.exists();dest.write_text(code,encoding='utf-8',newline='\n')
wrapper="from pathlib import Path\nimport runpy\nrunpy.run_path(str(Path(__file__).resolve().parent/'ceiling_comparison_uniform_ready.py'),run_name='__main__')\n"
(p/'ceiling_comparison.py').write_text(wrapper,encoding='utf-8',newline='\n')
subprocess.run([sys.executable,str(p/'ceiling_comparison.py')],check=True,capture_output=True,text=True)
current=json.loads((p/'ceiling_comparison.json').read_text())
assert [(r['h'],r['s'],r['observed_pflops']) for r in current['main_performance_comparison']]==[(r['h'],r['s'],r['observed_pflops']) for r in previous['main_performance_comparison']]

code=(p/'controller_bound.py').read_text(encoding='utf-8')
code=replace(code,"current = json.loads((root / 'pipeline_ready_relaxed_summary.json').read_text())\nready_latency = current['parameters']['ready_check']\nassert ready_latency == 0 and not current['ready_check_parameter_accepted']",
                  "current = json.loads((root / 'pipeline_uniform_ready_extension.json').read_text())\nready_latency = current['uniform_ready_cycles']\nassert ready_latency > 0 and not current['full_FA_timing_used']")
code=replace(code,"Ready-check delay is relaxed to zero after the old calibration withdrawal.","Ready-check uses the independent uniform-address result calibration.")
code=replace(code,"status='conditional optimistic bound after61-cycle parameter withdrawal, not a complete model',",
                  "status='conditional optimistic bound with uniform-address calibration, not a complete model',")
code=replace(code,"ready_check_status='unknown;0 is an optimistic relaxation, not measured latency',",
                  "ready_check_status='Independent uniform-address ready result; native mixed-context transfer conditional',")
code=replace(code,"'old61-cycle ready parameter withdrawn; unknown result delay relaxed to0',",
                  "'old61-cycle parameter withdrawn; all four controller checks use independently calibrated uniform-address ready result',")
(p/'controller_bound.py').write_text(code,encoding='utf-8',newline='\n')
subprocess.run([sys.executable,str(p/'controller_bound.py')],check=True,capture_output=True,text=True)
assert observed_hashes=={n:sha((p/n).read_bytes()) for n in observations}
result=dict(status='PASS',uniform_ready_cycles=uniform['uniform_ready_cycles'],matched_nodes=5,unknown_vector_nodes=6,
            combined_bound_cycles=current['model']['conditional_combined_bound_cycles'],prior_bound_cycles=previous['model']['conditional_combined_bound_cycles'],
            original_performance_sources_unchanged=observed_hashes,raw_model_archive=manifest,
            complete_hardware_bottleneck_proven=False)
(p/'uniform_ready_integration.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps({k:v for k,v in result.items() if k!='raw_model_archive'},indent=2))
