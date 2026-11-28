"""Current conservative bound after withdrawing the61-cycle ready transfer.

Construct theory before reading full-FA observations. Historical61-derived
phase/cycle/window results are deliberately not imported.
"""
from pathlib import Path
import hashlib,json
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
issue=json.loads((p/'issue_resource_bound.json').read_text())
fresh=json.loads((p/'pipeline_ready_relaxed_summary.json').read_text())
retraction=json.loads((p/'ready_check_retraction.json').read_text())
heldout=json.loads((p/'ready_wait_unroll_summary.json').read_text())
raw=json.loads((p/'native_register_dependency_ready_relaxed.json').read_text())
assert fresh['parameters']['ready_check']==0 and not fresh['previous_resource_cuts_reused']
assert not fresh['full_FA_timing_used'] and not fresh['ready_check_parameter_accepted']
assert retraction['withdrawn_ready_check_cycles']==61 and not retraction['new_ready_delay_accepted']
assert not heldout['all_frozen_checks_passed'] and not heldout['full_FA_timing_used']
assert raw['parameters']['ready_check']==0 and not raw['missing_known_constraints']
for r in fresh['rounds']:
    b=(p/r['file']).read_bytes();assert sha(b)==r['sha256']
    proof=json.loads(b)
    assert proof['parameters']['ready_check']==0 and not proof['previous_resource_cuts_reused']
    assert proof['all_new_threshold_work_witnesses_verified']
extension=json.loads((p/'pipeline_ready_relaxed_extension_summary.json').read_text())
closure_audit=json.loads((p/'pipeline_ready_relaxed_fixed_point_audit.json').read_text())
assert extension['selected_operator_fixed_point'] and closure_audit['selected_operator_fixed_point']
assert not extension['full_FA_timing_used'] and not closure_audit['full_FA_timing_used']
assert not extension['new_hardware_parameter'] and not closure_audit['new_hardware_parameter']
assert closure_audit['parameters']==fresh['parameters']
assert closure_audit['maximum_excess_cycles']==0
assert closure_audit['conditional_recurrence_exact']==extension['selected_graph_exact']
assert sha((p/extension['parent_summary']['name']).read_bytes())==extension['parent_summary']['sha256']
for r in extension['records']:
    b=(p/r['file']).read_bytes();assert sha(b)==r['sha256']
    proof=json.loads(b)
    assert proof['parameters']==fresh['parameters'] and not proof['previous_resource_cuts_reused']
    assert proof['all_new_threshold_work_witnesses_verified']
assert closure_audit['source']==dict(name=extension['records'][-1]['file'],sha256=extension['records'][-1]['sha256'])
grid=json.loads((p/'mma_grid_scale_summary.json').read_text())
sustained=json.loads((p/'mma_grid_sustained_summary.json').read_text())
assert grid['full_device_148_distinct_SM_checks'] and sustained['all_148_SM_checks_passed']
assert grid['ordinary_launches']==642 and sustained['ordinary_launches']==80
assert not grid['new_FA_parameters'] and not sustained['new_FA_parameters']
assert grid['no_full_FA_timing_inputs'] and sustained['no_full_FA_timing_inputs']
flops_per_sm_tile=4*128**3;sm_count=148;tensor_cycles=flops_per_sm_tile/16384
period=max(extension['selected_graph_cycles'],issue['conditional_mod4_mapping_issue_cycles_at_least'],tensor_cycles)
assert period==fresh['combined_bound_cycles']
fraction=tensor_cycles/period;nominal=4.5*fraction
def peak_at_mhz(mhz):return sm_count*flops_per_sm_tile/period*mhz*1e6/1e15
model=dict(
    status='Current conditional optimistic bound after61-cycle calibration retraction; actual bottleneck and tightness unproved',
    scope='native A ResidualMask steady unmasked body, D128, equal heads,2SM',
    flops_per_sm_tile=flops_per_sm_tile,tensor_resource_cycles=tensor_cycles,
    score_ex2_resource_cycles=128*128*(26/32)/32,
    mapping_independent_issue_cycles=issue['mapping_independent_issue_cycles_at_least'],
    conditional_issue_bound_cycles=issue['conditional_mod4_mapping_issue_cycles_at_least'],
    ready_check_cycles_used=0,ready_check_status='unknown;0 is an optimistic relaxation, not an accepted measured latency',
    withdrawn_ready_check_cycles=61,prospective38_cycle_model_accepted=False,
    independent_recurrence_parameters=fresh['parameters'],
    fresh_resource_window_graph_exact=extension['selected_graph_exact'],
    fresh_resource_window_graph_cycles=extension['selected_graph_cycles'],
    fresh_resource_window_rounds=len(fresh['rounds'])+len(extension['records']),
    fresh_resource_window_fixed_point=extension['selected_operator_fixed_point'],
    fresh_resource_window_independent_audit=dict(windows=closure_audit['windows_verified'],
        resource_windows=closure_audit['resource_windows_verified'],
        maximum_excess_cycles=closure_audit['maximum_excess_cycles'],
        full_hardware_bottleneck_proven=False),
    old61_dependent_constraints_reused=False,
    conditional_combined_bound_cycles=period,same_clock_dense_peak_fraction_at_most=fraction,
    nominal_4_5_pflops_normalized_ceiling=nominal,ceiling_at_2032_mhz_pflops=peak_at_mhz(2032),
    full_device_TC_capacity_validation=dict(ordinary_launches=722,full_device_service_cycles_per_pair=512,
        power_cap_and_base_clock_regimes_validated=False,note='Prior independent full-grid and sustained results retain their documented clock/load scope.'),
    native_known_arithmetic_RAW_uses_checked=raw['known_latency_register_uses'],
    native_known_arithmetic_RAW_missing=len(raw['missing_known_constraints']),
    measured_fa_inputs_used_for_model=False,assumptions=issue['assumptions'],
    limitations=['61-derived controller/phase/loader/window certificates are historical and not used here.',
                 'Remaining native handoff/completion/resource parameters retain their independently documented transfer assumptions.',
                 'Shared issue capacity, selected path and modulo-four grouping are conditional.',
                 'Unknown arbitration,RF contention,TMA completion and late-producer waits remain omitted.',
                 'The strongest established constraint is not proved to be the actual dominant hardware bottleneck.'],
    finite_shape_note='Asymptotic steady-state ceiling; NoMask aligned kernel not covered.',
    source_sha256={n:sha((p/n).read_bytes()) for n in ['pipeline_ready_relaxed_summary.json','ready_check_retraction.json',
                       'ready_wait_unroll_summary.json','native_register_dependency_ready_relaxed.json','issue_resource_bound.json',
                       'pipeline_ready_relaxed_extension_summary.json','pipeline_ready_relaxed_fixed_point_audit.json']})

# Complete FA measurements are comparison-only and are opened after model construction.
observed=json.loads((p/'ablation_summary.json').read_text());comparison=[]
for r in observed:
    if r['q'] not in (170100,510300):continue
    actual=r['ldred_tflops']/1000
    comparison.append(dict(h=r['h'],s=r['q'],observed_pflops=actual,fraction_of_nominal_dense_peak=actual/4.5,
        ratio_to_nominal_normalized_bound=actual/nominal,ratio_to_2032_mhz_bound=actual/peak_at_mhz(2032),
        clock_warning='Main clocks vary; these are named reference-clock ratios, not measured same-clock utilization.'))
fixed=[r for r in json.loads((p/'fixed_clock_summary.json').read_text()) if r['q']==170100 and r['arm']=='ldred32']
assert len(fixed)==1;r=fixed[0];actual=4*16*170100**2*128/(r['best_ms']*1e-3)/1e15;lo,hi=r['mhz_range']
diagnostic=dict(h=16,s=170100,observed_best_ms=r['best_ms'],observed_pflops=actual,observed_mhz_range=[lo,hi],
    conditional_ceiling_pflops_range=[peak_at_mhz(lo),peak_at_mhz(hi)],ratio_range=[actual/peak_at_mhz(hi),actual/peak_at_mhz(lo)],
    interpretation='Separate NCU base-clock diagnostic; frequency range covers accepted runs. Independent full-grid base capacity remains unvalidated.')
result=dict(model=model,main_performance_comparison=comparison,base_clock_diagnostic=diagnostic)
(p/'ceiling_comparison.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps(dict(period=period,nominal_pflops=nominal,at2032=peak_at_mhz(2032),comparison=comparison,base=diagnostic),indent=2))
