"""Validate completed hardware reports without launching GPU work."""
from pathlib import Path
import csv, hashlib, json
p = Path(__file__).resolve().parent
read = lambda name: json.loads((p / name).read_text())
sha = lambda b: hashlib.sha256(b).hexdigest()
a = read('fp8_read_hardware.json')
ordinary = read('fp8_read_controls_extended_audit.json')
static = read('fp8_read_controls_static_audit.json')
assert a['status'] == 'SIX HARDWARE PROFILES PASS' and len(a['records']) == 6
assert ordinary['configurations'] == 378 and ordinary['all_equivalent_outputs_bit_identical']
assert not a['SourceCounters_used'] and not a['full_FA_timing_used']
assert not a['profiling_time_used_as_model_parameter']
reference = read('fp8_read_controls_rz_original_try0.results.json')
ref = {Path(r['name']).name: (p / r['name']).read_bytes() for r in reference['output_files']}
count_keys = [k for k in a['records'][0]['counters'] if k.startswith('smsp__inst_')]
records = []
for rec in a['records']:
    stem = rec['prefix']
    v = next(v for v in static['variants'] if (v['c_source'], v['fma_reuse']) == (rec['c_source'], rec['fma_reuse']))
    assert rec['driver_sha256'] == static['driver_sha256']
    assert rec['cubin_sha256'] == v['sha256'] == sha((p / v['filename']).read_bytes())
    log = (p / (stem + '.log')).read_text()
    rows = [json.loads(s) for s in log.splitlines() if s.startswith('{')]
    assert len(rows) == 18
    outputs = []
    for r in rows:
        assert r['a'] == 3 and r['b'] == 1 and r['max_abs_error'] <= 1e-6
        assert len(r['launch_output_digests']) == 20 and len(set(r['launch_output_digests'])) == 1
        f = p / (stem + '_outputs') / r['output_file']
        b = f.read_bytes()
        assert b == ref[f.name]
        outputs.append(dict(name=f.relative_to(p).as_posix(), bytes=len(b), sha256=sha(b)))
    telemetry = [json.loads(s) for s in (p / (stem + '.telemetry.jsonl')).read_text().splitlines()]
    assert telemetry and all(not r['foreign'] for r in telemetry)
    rows_csv = [r for r in csv.DictReader((p / (stem + '.csv')).read_text().splitlines()) if r.get('ID', '').isdigit()]
    assert len(rows_csv) == 1
    for k, value in rec['counters'].items():
        assert float(rows_csv[0][k].replace(',', '')) == value
    assert all(rec['counters'][k] == a['records'][0]['counters'][k] for k in count_keys)
    files = []
    for suffix in ['.log', '.csv', '.telemetry.jsonl', '.ncu-rep']:
        f = p / (stem + suffix); b = f.read_bytes()
        files.append(dict(name=f.name, bytes=len(b), sha256=sha(b)))
    records.append(dict(prefix=stem, golden_configurations=18, output_files=outputs,
                        telemetry_samples=len(telemetry), no_foreign_observed=True, artifacts=files))
result = dict(status='PASS six hardware profiles, all work counts identical, all final output bytes identical',
              records=records, ordinary_configurations=378, profiled_host_configurations=108,
              hardware_profile_count=6, profiler_replay_launch_count_not_inferred=True,
              common_instruction_counts={k: a['records'][0]['counters'][k] for k in count_keys},
              prospective_slot_hypothesis='NOT ESTABLISHED: R4 C-reuse clear unchanged, B-reuse clear adds about65 cycles',
              accepted_new_FA_cycle_parameter=False, full_FA_timing_used=False,
              limitations=['Stall sums are diagnostic warp-cycle counters, not universal per-instruction latency',
                           'Pipe instruction counter families overlap; do not sum them into a total',
                           'NCU report durations are not model inputs',
                           'Foreign process absence is supported by sampled telemetry, not continuous observation'])
(p / 'fp8_read_hardware_audit.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps({k:v for k,v in result.items() if k != 'records'}, indent=2))
