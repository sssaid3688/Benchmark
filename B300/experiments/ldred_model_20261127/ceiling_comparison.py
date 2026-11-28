"""Keep theory construction separate from measured-performance comparison.

This is the current conditional, loose bound, not a fitted full-FA prediction.
The timing/throughput datasets are opened ONLY after the model is constructed.
"""
from pathlib import Path
import hashlib,json
p=Path(__file__).resolve().parent
issue=json.loads((p/'issue_resource_bound.json').read_text())
recurrence=json.loads((p/'pipeline_cycle_named_branch.json').read_text())
forward=json.loads((p/'pipeline_cycle_forward_branch.json').read_text())
commit_read=json.loads((p/'pipeline_cycle_commit_read.json').read_text())
phase=json.loads((p/'softmax_phase_forward_branch.json').read_text())
ex2=json.loads((p/'pipeline_cycle_ex2_result.json').read_text())
ex2_phase=json.loads((p/'softmax_phase_ex2_result.json').read_text())
loader=json.loads((p/'loader_cycle_bound.json').read_text())
slot_feedback=json.loads((p/'loader_slot_feedback.json').read_text())
copy_stream=json.loads((p/'copy_mma_stream_ordered_result_model.json').read_text())
fp8_resources=json.loads((p/'fp8_resource_audit.json').read_text())
fp8_c_rotation=json.loads((p/'fp8_c_rotation_audit.json').read_text())
fp8_fma_duty=json.loads((p/'fp8_fma_duty_audit.json').read_text())
fp8_read_controls=json.loads((p/'fp8_read_controls_extended_audit.json').read_text())
fp8_read_hardware=json.loads((p/'fp8_read_hardware_audit.json').read_text())
resource_windows=json.loads((p/'pipeline_resource_window_certificate.json').read_text())
closure_fixed=json.loads((p/'pipeline_closure_fixed_point_audit.json').read_text())
yield_rejection=json.loads((p/'one_cycle_only_yield_rejection.json').read_text())
dispatch_duty=json.loads((p/'fp8_dispatch_duty_audit.json').read_text())
yield_reuse=json.loads((p/'fp8_yield_reuse_audit.json').read_text())
tc_grid=json.loads((p/'mma_grid_scale_summary.json').read_text())
assert tc_grid['status']=='ALL OUTPUTS AND RECORDS PASS' and tc_grid['ordinary_launches']==642
assert tc_grid['no_full_FA_timing_inputs'] and tc_grid['full_device_148_distinct_SM_checks']
assert tc_grid['new_FA_parameters']==[]
assert all(r['slope_within_frozen_one_percent'] for r in tc_grid['independent_slope_tests'])
assert all(h['all_retained_windows_within_frozen_256_cycle_tolerance']
           for r in tc_grid['independent_slope_tests'] for h in r['held_out'])
tc_full=[r for r in tc_grid['independent_slope_tests'] if r['clusters']==74]
assert len(tc_full)==2 and all(r['median_slope']==512 for r in tc_full)
tc_sustained=json.loads((p/'mma_grid_sustained_summary.json').read_text())
assert tc_sustained['ordinary_launches']==80 and tc_sustained['retained_windows']==768000
assert tc_sustained['no_full_FA_timing_inputs'] and tc_sustained['new_FA_parameters']==[]
assert tc_sustained['same_complete_device_code_as_short_probe'] and tc_sustained['all_148_SM_checks_passed']
assert all(r['all_windows_within_frozen_tolerance'] for r in tc_sustained['configurations'])
assert closure_fixed['selected_window_operator_fixed_point'] and not closure_fixed['full_FA_timing_used']
assert closure_fixed['conditional_recurrence_cycles']==resource_windows['conditional_recurrence_cycles']
assert not yield_rejection['full_FA_timing_used'] and yield_rejection['predicted_mixed_delta_cycles_per_loop']==0
assert all(not d['full_FA_timing_used'] and not d['accepted_new_FA_cycle_parameter'] for d in (dispatch_duty,yield_reuse))
assert dispatch_duty['configurations']+yield_reuse['configurations']==234
dispatch_controls=[json.loads((p/(stem+'_audit.json')).read_text()) for stem in
    ('fp8_fma_source_swap','fp8_nop_yield','fp8_f2fp_yield')]
assert not resource_windows['full_FA_timing_used'] and not resource_windows['new_hardware_parameter']
assert not resource_windows['period_one_assumed'] and not resource_windows['dispatch_policy_assumed']
assert all(not d['full_FA_timing_used'] and not d['accepted_new_FA_cycle_parameter'] for d in dispatch_controls)
assert sum(d['configurations'] for d in dispatch_controls)==450
assert not fp8_read_controls['full_fa_timing_used'] and not fp8_read_controls['accepted_new_FA_cycle_parameter']
assert not fp8_read_hardware['full_FA_timing_used'] and not fp8_read_hardware['accepted_new_FA_cycle_parameter']
assert not fp8_c_rotation['full_FA_timing_used'] and not fp8_fma_duty['full_FA_timing_used']
assert not fp8_c_rotation['accepted_new_FA_cycle_parameter'] and not fp8_fma_duty['accepted_new_FA_cycle_parameter']
assert not fp8_resources['full_fa_timing_used']
assert all(r['alu_peak_warp_instructions_per_smsp_cycle']==0.5 for r in fp8_resources['loop_count_audits'])
assert copy_stream['active_for_hardware_inference'] and copy_stream['explicit_tcgen05_sync_pairs']==5
assert not copy_stream['full_fa_timing_used'] and copy_stream['conditional_cycles_per_pair']==512
window_results=[json.loads((p/name).read_text()) for name in
    ('pipeline_window_n1.json','pipeline_window_cuts_n2.json','pipeline_window_cuts_n4.json')]
assert all(not r['full_fa_timing_used'] and not r['period_one_assumed'] for r in window_results)
window_bound=max(r['cycles_per_phase_lower_bound'] for r in window_results)
sm_count=148
flops_per_sm_tile=4*128*128*128
dense_flops_per_sm_cycle=16384
tensor_cycles=flops_per_sm_tile/dense_flops_per_sm_cycle
period=max(issue['conditional_mod4_mapping_issue_cycles_at_least'],
           recurrence['recurrence_cycles'],forward['recurrence_cycles'],
           commit_read['recurrence_cycles'],phase['conditional_lower_bound'],
           ex2['recurrence_cycles'],ex2_phase['conditional_lower_bound'],
           loader['conditional_cycles_per_kv_tile'],slot_feedback['baseline']['cycles_per_kv'],
           window_bound,copy_stream['conditional_cycles_per_pair'],tensor_cycles,
           resource_windows['conditional_recurrence_cycles'])
fraction=tensor_cycles/period
nominal=4.5*fraction
def peak_at_mhz(mhz):return sm_count*flops_per_sm_tile/period*mhz*1e6/1e15
model={
    'status':'conditional optimistic bound; complete bottleneck and tightness remain unproved',
    'scope':'native A ResidualMask steady unmasked body, D=128, equal heads, 2-SM',
    'flops_per_sm_tile':flops_per_sm_tile,
    'tensor_resource_cycles':tensor_cycles,
    'full_device_TC_capacity_validation':{
        'same_binary_resident_cluster_counts':[1,8,37,74],
        'ordinary_launches':642,'full_configurations':32,
        'full_device_median_slopes_cycles_per_pair':[r['median_slope'] for r in tc_full],
        'full_device_heldout_max_window_error_cycles':max(h['max_absolute_error'] for r in tc_full for h in r['held_out']),
        'raw_summary_sha256':hashlib.sha256((p/'mma_grid_scale_summary.json').read_bytes()).hexdigest(),
        'sustained_launches':80,'sustained_retained_windows':768000,
        'sustained_max_window_error_cycles':max(r['max_absolute_error'] for r in tc_sustained['configurations']),
        'sustained_process_max_power_w':tc_sustained['telemetry']['power_w_range'][1],
        'sustained_raw_summary_sha256':hashlib.sha256((p/'mma_grid_sustained_summary.json').read_bytes()).hexdigest(),
        'power_cap_and_base_clock_regimes_validated':False,
        'note':'Independent cooperative-grid probe supports 512-cycle service at 148-SM residency; no softmax/TMA/native mixed-resource contention and no new per-KV intercept added'},
    'FP8_conversion_ALU_peak_warp_instructions_per_SMSP_cycle':0.5,
    'FP8_conversion_capacity_cycles_per_warp_instruction':2,
    'FP8_C_source_contention_note':'Same-value C-source rotations and FMA duty controls confirm stronger contention for distinct C; effect disappears with FMA replaced by schedule-preserving NOPs. No universal reservation or fixed conversion delay accepted',
    'FP8_C_source_and_duty_validated_configurations':fp8_c_rotation['configurations']+fp8_fma_duty['configurations'],
    'FP8_read_reuse_validated_configurations':fp8_read_controls['configurations'],
    'FP8_read_reuse_hardware_profiles':fp8_read_hardware['hardware_profile_count'],
    'FP8_read_reuse_note':'Exact source-field and reuse-bit controls establish interaction; prospective simple C-slot eviction hypothesis not supported by R4 control. Equal hardware work counts, differing dispatch stalls are diagnostic only. No accepted new cycle parameter',
    'FP8_dispatch_controls_validated_configurations':450,
    'FP8_dispatch_controls_note':'NOP raw0 delay1 adds one cycle in the single-warp probe; delay2 F2FP hides this local bubble but substantially changes mixed scheduling. Source-position swap reverses R5-R4 sign; reuse-off closeness prediction fails. No universal arbitration or RF model accepted',
    'FP8_dispatch_coupling_validated_configurations':234,
    'FP8_dispatch_coupling_note':'Independent full arithmetic yield gap80.814..82.587 cycles/loop collapses to -1.069..1.698 with FMA reuse disabled; numerical identity and all launch digests independently reconstructed. This is interaction evidence, not a per-FA-operation latency',
    'next_cycle_only_yield_model_rejected':True,
    'causal_resource_window_recurrence_cycles':resource_windows['conditional_recurrence_cycles'],
    'causal_resource_window_cuts_verified':resource_windows['total_cuts_verified'],
    'causal_resource_window_selected_operator_fixed_point':True,
    'causal_resource_window_fixed_point_windows_verified':closure_fixed['windows_verified'],
    'causal_resource_window_note':'Frozen-parent induction of same-resource release/work/completion windows; exact cycle ratio only for the relaxed recurrence graph. No period-one or dispatch-policy assumption; full bottleneck/tightness unproved',
    'independent_tensor_stream_with_two_scale_copies_cycles':copy_stream['conditional_cycles_per_pair'],
    'finite_pipeline_window_conditional_cycles':window_bound,
    'finite_pipeline_window_note':'Causally enclosed 1/2/4-phase windows; lower bounds only, no period-one assumption',
    'score_ex2_resource_cycles':128*128*(26/32)/32,
    'controller_recurrence_bound_cycles':recurrence['recurrence_cycles'],
    'forward_branch_conditional_recurrence_cycles':forward['recurrence_cycles'],
    'commit_read_conditional_recurrence_cycles':commit_read['recurrence_cycles'],
    'commit_operand_read_cycles':commit_read['parameters']['commit_operand_read'],
    'post_branch_phase_conditional_lower_bound':phase['conditional_lower_bound'],
    'ex2_result_conditional_recurrence_cycles':ex2['recurrence_cycles'],
    'ex2_result_phase_conditional_lower_bound':ex2_phase['conditional_lower_bound'],
    'ex2_result_cycles':ex2['parameters']['ex2_result'],
    'loader_intrinsic_conditional_cycles':loader['conditional_cycles_per_kv_tile'],
    'loader_slot_feedback_conditional_cycles':slot_feedback['baseline']['cycles_per_kv'],
    'loader_note':'TMA operand-read 13/14 and 12-slot ring causality included; TMA data completion and return tails still optimistic zero',
    'branch_transfer_note':'10-cycle forward-uniform lower constraint extrapolates local measured targets; backward/P branches unchanged',
    'independent_recurrence_parameters':recurrence['parameters'],
    'mapping_independent_issue_cycles':issue['mapping_independent_issue_cycles_at_least'],
    'conditional_issue_bound_cycles':issue['conditional_mod4_mapping_issue_cycles_at_least'],
    'conditional_combined_bound_cycles':period,
    'same_clock_dense_peak_fraction_at_most':fraction,
    'nominal_4_5_pflops_normalized_ceiling':nominal,
    'ceiling_at_2032_mhz_pflops':peak_at_mhz(2032),
    'measured_fa_inputs_used_for_model':False,
    'assumptions':issue['assumptions'],
    'finite_shape_note':'Asymptotic steady-state ceiling. Prologue, epilogue, padding, waves and extra waits can lower achieved throughput. Not applied to aligned NoMask kernel.'
}
# All numbers above are fixed before consulting observed FA performance.
observed=json.loads((p/'ablation_summary.json').read_text())
comparison=[]
for r in observed:
    if r['q'] not in (170100,510300):continue
    actual=r['ldred_tflops']/1000
    comparison.append({
        'h':r['h'],'s':r['q'],'observed_pflops':actual,
        'fraction_of_nominal_dense_peak':actual/4.5,
        'ratio_to_nominal_normalized_bound':actual/nominal,
        'ratio_to_2032_mhz_bound':actual/peak_at_mhz(2032),
        'clock_warning':'Main benchmark clocks vary. These ratios use explicitly named reference clocks, not measured same-clock utilization.'
    })
fixed=json.loads((p/'fixed_clock_summary.json').read_text())
fixed=[r for r in fixed if r['q']==170100 and r['arm']=='ldred32']
assert len(fixed)==1
r=fixed[0]
actual=4*16*170100**2*128/(r['best_ms']*1e-3)/1e15
lo,hi=r['mhz_range']
diagnostic={
    'h':16,'s':170100,'observed_best_ms':r['best_ms'],'observed_pflops':actual,
    'observed_mhz_range':[lo,hi],
    'conditional_ceiling_pflops_range':[peak_at_mhz(lo),peak_at_mhz(hi)],
    'ratio_range':[actual/peak_at_mhz(hi),actual/peak_at_mhz(lo)],
    'interpretation':'Separate NCU base-clock diagnostic. Frequency range covers all accepted runs; no unpaired best-cycle/best-time combination. Full-FA timing is comparison-only.'
}
result={'model':model,'main_performance_comparison':comparison,'base_clock_diagnostic':diagnostic}
(p/'ceiling_comparison.json').write_text(json.dumps(result,indent=2),newline='\n')
print(json.dumps(result,indent=2))
