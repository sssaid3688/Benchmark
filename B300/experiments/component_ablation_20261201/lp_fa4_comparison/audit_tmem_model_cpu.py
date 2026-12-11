#!/usr/bin/env python3
"""Logical TMEM model against archived raw NCU counters, without device imports."""
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
source = HERE / 'NCU_AUDIT.json'
rows = []
for observed in json.loads(source.read_text(encoding='utf-8'))['rows']:
    s = observed['sequence']
    c, n = 40 * ((s + 255) // 256), (s + 127) // 128
    w = c * n
    score, prob = 131072 * w, 32768 * w
    stats, final_o, full_corr = 1024 * c * (n - 1), 131072 * c, 131072 * c * (n - 1)
    raw_r, raw_w = int(observed['raw_tmem_read']), int(observed['raw_tmem_write'])
    factor = Fraction(score - prob + final_o, raw_r - raw_w)
    u = raw_w * factor - prob - stats
    assert factor == 256
    assert raw_r * factor == score + stats + final_o + u
    ratio = u / full_corr
    rows.append({'sequence': s, 'C_logical_doubleQ_work_tiles': c, 'N_KV_tiles': n, 'W_C_times_N': w,
                 'raw_LDT': raw_r, 'raw_STT': raw_w,
                 'hypothesized_logical_byte_per_raw_count': str(factor),
                 'score_read_logical_bytes': score, 'P_write_logical_bytes': prob,
                 'stats_each_direction_logical_bytes': stats, 'final_O_read_logical_bytes': final_o,
                 'correction_inferred_each_direction_logical_bytes': int(u),
                 'full_execute_correction_each_direction_logical_bytes': full_corr,
                 'model_inferred_body_volume_pct': float(ratio * 100),
                 'read_write_model_closes_exactly': True,
                 'predicted_fixed_skip_raw_LDT': str(Fraction(score + stats + final_o, 256)),
                 'predicted_fixed_skip_raw_STT': str(Fraction(prob + stats, 256)),
                 'predicted_fixed_execute_raw_LDT': str(Fraction(score + stats + final_o + full_corr, 256)),
                 'predicted_fixed_execute_raw_STT': str(Fraction(prob + stats + full_corr, 256))})
record = {'status': 'CPU_EXACT_MODEL_CLOSURE_HYPOTHESIS_NOT_DYNAMIC_EVENT_VALIDATION',
          'source': str(source), 'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
          'script_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
          'rescale_threshold_log2': math.log2(448 / 256),
          'counter_mapping_officially_established': False,
          'fixed_skip_execute_counter_validation_done': False,
          'actual_event_count_claimed': False, 'rows': rows}
(HERE / 'TMEM_MODEL_AUDIT.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
print(json.dumps(record, indent=2))
