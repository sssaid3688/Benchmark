#!/usr/bin/env python3
"""Re-audit the rejected TMEM model against actual fixed-policy counters."""
from fractions import Fraction
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
READ = 'sm__mem_tensor_reads_op_ldt.sum'
WRITE = 'sm__mem_tensor_writes_op_stt.sum'
OPS = 'sm__ops_path_tensor_op_utcqmma_src_fp8_dst_fp32_sparsity_off.sum'
INST = 'sm__inst_executed_pipe_tensor.sum'
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def fraction(x):
    return {'numerator': x.numerator, 'denominator': x.denominator, 'decimal': float(x)}

baseline_path = HERE / 'NCU_AUDIT.json'
baseline = {r['sequence']: r for r in json.loads(baseline_path.read_text())['rows']}
rows = []
for s in (170100, 510300):
    c, n = 40 * ((s + 255) // 256), (s + 127) // 128
    w = c * n
    policies = {}
    for policy in ('skip', 'execute'):
        path = HERE / 'guard_counter_evidence_v1' / f'lp_guard_counters_{policy}_{s}_v1/result.json'
        data = json.loads(path.read_text())
        assert data['status'] == 'RECORDED_EXACT_POLICY_COUNTERS'
        assert data['exact_loaded_function_verified'] and data['selected_source_matches_expected']
        assert int(data['metrics'][OPS]) == baseline[s]['hardware_fp8_ops']
        assert int(data['metrics'][INST]) == baseline[s]['tensor_instructions']
        policies[policy] = {'read': int(data['metrics'][READ]), 'write': int(data['metrics'][WRITE]),
                            'source_path': str(path), 'source_sha256': sha(path),
                            'observation': data['observation'],
                            'TC_active_pct': float(data['metrics']['sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'])}
    r0, t0 = policies['skip']['read'], policies['skip']['write']
    r1, t1 = policies['execute']['read'], policies['execute']['write']
    rn, tn = int(baseline[s]['raw_tmem_read']), int(baseline[s]['raw_tmem_write'])
    assert r1 - r0 == t1 - t0
    assert rn - r0 == tn - t0
    ratio_read = Fraction(rn - r0, r1 - r0)
    ratio_write = Fraction(tn - t0, t1 - t0)
    assert ratio_read == ratio_write
    full_o_payload = 131072 * c * (n - 1)
    bulk_factor = Fraction(full_o_payload, r1 - r0)
    assert bulk_factor == 256
    logical_stats = 1024 * c * (n - 1)
    old_skip_r = Fraction(131072 * w + logical_stats + 131072 * c, 256)
    old_skip_t = Fraction(32768 * w + logical_stats, 256)
    assert r0 - old_skip_r == t0 - old_skip_t == 4 * c * (n - 1)
    stats_raw_residual = t0 - Fraction(32768 * w, 256)
    assert stats_raw_residual == 8 * c * (n - 1)
    rows.append({'sequence': s, 'C': c, 'N': n, 'W': w, 'native_raw_read': rn, 'native_raw_write': tn,
                 'policies': policies, 'execute_minus_skip_each_direction_raw': r1 - r0,
                 'native_minus_skip_each_direction_raw': rn - r0,
                 'observed_correction_volume_fraction_without_normalization': fraction(ratio_read),
                 'observed_correction_volume_pct': float(ratio_read * 100),
                 'bulk_O_payload_to_raw_difference_factor': fraction(bulk_factor),
                 'old_fixed_skip_model_error_each_direction_raw': int(r0 - old_skip_r),
                 'logical_scalar_stats_payload_each_direction_bytes': logical_stats,
                 'scalar_stats_raw_residual_each_direction': int(stats_raw_residual),
                 'scalar_stats_count_equivalent_bytes_if_bulk_factor_applied': int(stats_raw_residual * 256),
                 'scalar_stats_logical_payload_doubled_claimed': False,
                 'scalar_minimum_transaction_256B_proven': False,
                 'MMA_ops_and_instructions_equal_baseline': True})
record = {'status': 'FIXED_COUNTER_DIFFERENCE_VALIDATED_OLD_STATS_CONVERSION_REJECTED',
          'GPU_launches': 0, 'source_baseline_sha256': sha(baseline_path),
          'script_sha256': sha(Path(__file__)),
          'rejected_old_body_percentages': [4.550457115114594, 2.278540770014509],
          'rows': rows,
          'interpretation': 'Per-O-body work volume relative to force-execute, inferred from selected-kernel raw counter differences; not a CTA event count or runtime fraction.',
          'scalar_counter_granularity_status': 'Unresolved: x1 logical payload remains 128B/warp; raw residual is consistent with doubled count-equivalent footprint, not proven physical traffic.'}
(HERE / 'TMEM_FIXED_COUNTER_AUDIT.json').write_text(json.dumps(record, indent=2) + '\n')
print(json.dumps({'status': record['status'], 'rows': [{'S': r['sequence'], 'body_volume_pct': r['observed_correction_volume_pct'],
                  'old_offset_raw': r['old_fixed_skip_model_error_each_direction_raw']} for r in rows]}, indent=2))
