#!/usr/bin/env python3
"""Static issue-work bounds, with explicit scheduler-mapping assumptions.

No full-FA durations, clock-derived FA cycles, or measured FA throughput are
inputs. This is a partial lower bound, not the complete recurrence model.
"""
import hashlib
import json
from pathlib import Path
from dependency_model import get_path

ROOT = Path(__file__).resolve().parent
SASS = ROOT / 'ldred32.sass'
RANGES = {
    'softmax_g0': [(0x9b00, 0x9ce0), (0x9d70, 0xac90),
                   (0xad00, 0xad60), (0xae20, 0xae80)],
    'softmax_g1': [(0x9b00, 0x9c40), (0x9ce0, 0x9d00),
                   (0x9d70, 0xa3f0), (0xa450, 0xad00),
                   (0xad40, 0xad60), (0xae20, 0xae80)],
    'correction_no_rescale': [(0x7c60, 0x7d70), (0x82f0, 0x8350)],
    'mma_controller': [(0x2820, 0x2fd0), (0x3000, 0x3530)],
}
counts = {name: len(get_path(SASS, ranges)) for name, ranges in RANGES.items()}
assert counts == dict(softmax_g0=284, softmax_g1=273,
                     correction_no_rescale=23, mma_controller=206)

# At least these instructions execute on the leader SM each steady tile.
# The load warp has a four-KV unrolled steady body, audited separately.
# Its instruction work enters the mapping-independent bound but does not
# exceed the critical MMA scheduler when the modulo-4 mapping applies.
load_ranges = [(0xe340, 0xf900)]
load_path = get_path(SASS, load_ranges)
assert len(load_path) == 348 and '0xe340' in load_path[-1]['asm']
load_per_tile = len(load_path) // 4
leader_work = 4 * sum(counts[k] for k in
                      ('softmax_g0', 'softmax_g1', 'correction_no_rescale'))
leader_work += counts['mma_controller'] + load_per_tile
four_scheduler_bound = leader_work / 4
mod4_bound = sum(counts.values())
result = {
    'status': 'partial optimistic issue-work bound; not a full FA prediction',
    'sass_sha256': hashlib.sha256(SASS.read_bytes()).hexdigest(),
    'path_ranges_hex': {k: [[hex(a), hex(b)] for a, b in v]
                        for k, v in RANGES.items()},
    'instructions_per_warp': counts,
    'load_warp_instructions_per_tile': load_per_tile,
    'load_unrolled_path_ranges_hex': [['0xe340', '0xf900']],
    'load_kv_unroll': 4,
    'conditional_load_scheduler_cycles_at_least': 284 + 273 + 23 + load_per_tile,
    'leader_sm_instructions_per_tile_at_least': leader_work,
    'issue_limit_warp_instructions_per_sm_cycle': 4,
    'issue_limit_warp_instructions_per_scheduler_cycle': 1,
    'issue_limit_evidence': 'NCU device attributes in ncu_model_q170100_raw.csv',
    'mapping_independent_issue_cycles_at_least': four_scheduler_bound,
    'conditional_mod4_mapping_issue_cycles_at_least': mod4_bound,
    'conditional_mod4_same_clock_dense_peak_fraction_at_most': 512 / mod4_bound,
    'conditional_mod4_ceiling_using_nominal_4_5_PFLOPS': 4.5 * 512 / mod4_bound,
    'conditional_mod4_ceiling_at_2032_MHz_PFLOPS':
        148 * 2032e6 * (4 * 128 ** 3) / mod4_bound / 1e15,
    'assumptions': [
        'ResidualMask steady unmasked native A path, same audited binary',
        'All listed predicated instructions consume one issue slot',
        'Four warp schedulers, at most one issued warp instruction each/cycle',
        '786-cycle bound additionally assumes static warp_index modulo 4 mapping',
        'Independent same-binary warp-mask probe supports modulo-4 resource-sharing classes',
        'The arithmetic probe does not separately identify issue and FP32 execution ports',
        'Load work is amortized over four KV tiles; polling, rescale, tails and other delays omitted',
        'Bounds constrain throughput; a scheduler simulation is not a proof of tightness',
        'No equation here asserts issue capacity is the actual maximum bottleneck',
    ],
}
result['mapping_evidence'] = {
    'source': 'warp_partition_try0.fit.json and warp_partition_audit.json',
    'single_warp_composite_slope': 76,
    'warp0_with_warp4_8_or12_composite_slope': 134,
    'warp0_with_other_warps_composite_slope': '76, except one reverse point yielding 75.99944',
    'same_partition_four_warps_composite_slope_range': [269.07719, 270.32385],
    'warps0_1_2_3_composite_slope': 76,
    'evidence_scope': 'Runtime mask, same binary, 512 threads and 179632 dynamic shared bytes, forward/reverse sweeps, all outputs checked',
    'transfer_limit': 'Shared-resource classes supported; native dynamic-register configuration and hardware scheduler mapping remain modeling assumptions',
}
(ROOT / 'issue_resource_bound.json').write_text(json.dumps(result, indent=2))
print(json.dumps(result, indent=2))
