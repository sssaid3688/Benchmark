"""Wait participation comparison with independent stream lengths and goldens."""
from pathlib import Path
from fractions import Fraction
import collections, hashlib, json, subprocess

p = Path(__file__).resolve().parent
b = Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8/b300_fa_mma_wait_width')
rows = json.loads((p / 'mma_wait_width_try0.results.json').read_text())
assert len(rows) == 80 and all(len(r['samples']) == 10 for r in rows)
groups = collections.defaultdict(dict)
for r in rows:
    groups[r['sweep'], r['flags'], r['wait_mask']][r['tiles']] = r
assert len(groups) == 8
fits = []
for (sweep, flags, mask), rs in sorted(groups.items()):
    slope = Fraction(rs[512]['min_cycles'] - rs[128]['min_cycles'], 384)
    intercept = rs[128]['min_cycles'] - 128 * slope
    residuals = {n: float(rs[n]['min_cycles'] - slope*n - intercept) for n in (64, 256)}
    assert abs(slope - 512) <= Fraction(13, 384)
    assert max(map(abs, residuals.values())) <= 13
    fits.append(dict(sweep=sweep, flags=flags, wait_mask=mask,
        cycles_per_pair=float(slope), slope_exact=str(slope),
        bracket_intercept=float(intercept), held_out_residual_cycles=residuals,
        minima={n:r['min_cycles'] for n,r in rs.items()}))
comparisons = []
for sweep in (0, 1):
    for n in (1, 2, 4, 8, 16, 32, 64, 128, 256, 512):
        value = lambda f,m: groups[sweep,f,m][n]['min_cycles']
        comparisons.append(dict(sweep=sweep, tiles=n,
            no_commit_lane=value(0,1), no_commit_warp=value(0,4294967295),
            four_commit_lane=value(7,1), four_commit_warp=value(7,4294967295),
            four_minus_zero_commit_lane=value(7,1)-value(0,1),
            four_minus_zero_commit_warp=value(7,4294967295)-value(0,4294967295)))
raw = (p / 'mma_wait_width_matched').read_bytes()
static = json.loads((p / 'mma_wait_width_patch_audit.json').read_text())
assert raw == b.read_bytes()
assert hashlib.sha256(raw).hexdigest() == static['matched_sha256']
ptx = subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump', '--dump-ptx', str(b)], text=True)
assert '.entry' not in ptx and '.version' not in ptx
telemetry = [json.loads(l) for l in (p / 'mma_wait_width_try0.telemetry.jsonl').read_text().splitlines()]
assert telemetry and all(not r['foreign'] for r in telemetry)
result = dict(status='PASS; active-warp controls invalidate transfer of elected-lane intercept',
    runtime_binary_sha256=hashlib.sha256(raw).hexdigest(), configs=80,
    warmups_per_config=10, samples_per_config=10,
    all_1600_launches_checked=True, values_checked_per_launch=65536,
    phase_checks_per_launch=16, active_mask_checks_per_launch=2,
    expected_start_active_mask=4294967295, wait_masks=[1,4294967295],
    actual_device_memory_sass_not_profiled=True, runtime_copy_hash_matches=True,
    no_ptx_fallback=True, no_foreign_gpu_apps_sampled=True,
    fit_lengths=[128,512], held_out_lengths=[64,256], fits=fits,
    paired_minimum_comparisons=comparisons,
    theoretical_service_parameter_remains=512,
    new_per_tile_latency_parameter=None,
    interpretation=[
        'In this same-image comparison, full-warp final waits remove the large elected-lane commit-related intercept difference',
        'Both wait widths preserve approximately 512-cycle long-stream pair service',
        'Timing differences are end-of-stream composites, not per-commit or per-FA-tile latencies',
        'Do not infer a specific retry mechanism or native FA speedup from these results'],
    limitations=static['limitations'])
(p / 'mma_wait_width_audit.json').write_text(json.dumps(result, indent=2))
print('WAIT_WIDTH_AUDIT_PASS', len(fits), 'fits; service range',
      min(r['cycles_per_pair'] for r in fits), max(r['cycles_per_pair'] for r in fits))
