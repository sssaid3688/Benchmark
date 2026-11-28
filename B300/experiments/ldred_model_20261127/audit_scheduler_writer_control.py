"""Full-byte audit of same-PC non-clock writers; no native FA timing inputs."""
from pathlib import Path
from collections import Counter, defaultdict
import hashlib, json, struct

p = Path(__file__).resolve().parent
sha = lambda b: hashlib.sha256(b).hexdigest()
BYTE_COUNT = 512 * 272

def fnv(data):
    h = 14695981039346656037
    for b in data:
        h = ((h ^ b) * 1099511628211) & ((1 << 64) - 1)
    return h

def overlap(clocks):
    events = [(t, change) for ts in clocks.values() for t, change in [(ts[0], 1), (ts[-1], -1)]]
    live = peak = 0
    for _, change in sorted(events):
        live += change
        peak = max(peak, live)
    return peak

runs = json.loads((p / 'scheduler_writer_runs.json').read_text())
static = json.loads((p / 'scheduler_writer_static_audit.json').read_text())
assert len(runs) == 9
assert sha((p / static['driver']).read_bytes()) == static['driver_sha256']
rows, files, telemetry = [], {}, []
launches = 0
for run in runs:
    assert run['driver_sha256'] == static['driver_sha256']
    cubin = p / ('scheduler_clock_trace_' + run['mode'] + '.cubin')
    assert sha(cubin.read_bytes()) == run['cubin_sha256']
    tf = p / (run['prefix'] + '.telemetry.jsonl')
    states = [json.loads(x) for x in tf.read_text().splitlines()]
    assert states and not any(x['foreign'] for x in states)
    telemetry.append(dict(file=tf.name, sha256=sha(tf.read_bytes()), samples=len(states)))
    assert len(run['configs']) == 26
    for c in run['configs']:
        original = Path(c['file'])
        f = p / original.parent.name / original.name
        data = f.read_bytes()
        assert len(data) == 20 * BYTE_COUNT and c['warmups'] == c['samples'] == 10
        files[str(f.relative_to(p))] = sha(data)
        mask = c['mask']
        samples, hist = [], Counter()
        for rep in range(20):
            block = memoryview(data)[rep*BYTE_COUNT:(rep+1)*BYTE_COUNT]
            assert fnv(block) == c['digests'][rep]
            warps, clocks, sm0 = [], {}, None
            for t in range(512):
                at = t * 272
                wid, sm, active, tag = struct.unpack_from('<4I', block, at)
                assert active == mask & (1 << (t // 32))
                expected = run['expected_marker'] if active and run['expected_marker'] >= 0 else t
                assert tag == expected
                if sm0 is None:
                    sm0 = sm
                assert sm == sm0
                if t % 32 == 0:
                    warps.append(wid)
                    ts = struct.unpack_from('<32Q', block, at+16)
                    if active:
                        assert all(b > a > 0 for a, b in zip(ts, ts[1:]))
                        clocks[t // 32] = ts
                    else:
                        assert ts == (0,) * 32
                else:
                    assert wid == warps[t // 32]
                    first = (t // 32 * 32) * 272
                    assert block[at+16:at+272] == block[first+16:first+272]
            assert len(set(warps)) == 16
            assert all(warps[w] % 4 == warps[w % 4] % 4 for w in range(16))
            launches += 1
            if rep >= 10:
                anchor = min(ts[0] for ts in clocks.values())
                relative = {w: [v-anchor for v in ts] for w, ts in clocks.items()}
                for ts in clocks.values():
                    hist.update(b-a for a, b in zip(ts, ts[1:]))
                samples.append(dict(rep=rep, smid=sm0, physical_warp_ids=warps, relative_clocks=relative,
                                    whole_observed_span=max(ts[-1] for ts in clocks.values())-anchor,
                                    peak_overlapping_trace_spans=overlap(clocks)))
        if len(clocks) == 1:
            assert min(hist) >= 13
        rows.append(dict(prefix=run['prefix'], kind=run['kind'], raw_yield=run['raw_yield'],
                         mode=run['mode'], sweep=c['sweep'], mask=mask, file=str(f.relative_to(p)),
                         delta_histogram=dict(sorted(hist.items())), samples=samples))
    print('INDEPENDENT_WRITER_AUDIT_PASS', run['prefix'], flush=True)

negative = json.loads((p / 'scheduler_writer_negative_audit.json').read_text())
assert len(negative) == 2
for n in negative:
    log = p / (n['prefix'] + '.log')
    assert sha(log.read_bytes()) == n['log_sha256']
    assert n['expected_rejection'] and 'return code 5' in n['error'] and 'TAG_MISMATCH' in log.read_text()
    tf = p / (n['prefix'] + '.telemetry.jsonl')
    states = [json.loads(x) for x in tf.read_text().splitlines()]
    assert states and not any(x['foreign'] for x in states)
    telemetry.append(dict(file=tf.name, sha256=sha(tf.read_bytes()), samples=len(states), negative=True))
assert len(rows) == 234 and launches == 4680
limits = ['Trace-span overlap is not the number of hardware-ready warps.',
          'Timestamp placement and fields are identical in all new arms; first timestamps do not establish initial readiness.',
          'All retained samples are reported, not independent minima combined into a synthetic trace.',
          'The pair changes only raw yield bits; cross-opcode comparisons also change the execution operation.',
          'No actual FA cycles or universal scheduler parameters are inferred.']
result = dict(status='PASS', configurations=len(rows), ordinary_launches=launches,
              retained_trace_samples=2340, negative_controls=negative, telemetry=telemetry,
              raw_files=files, runs=[{k:v for k,v in r.items() if k!='configs'} for r in runs],
              configurations_with_traces=rows, full_FA_timing_used=False, new_FA_parameters=[], limits=limits)
(p / 'scheduler_writer_result_audit.json').write_text(json.dumps(result, indent=2)+'\n')

grouped = defaultdict(list)
for r in rows:
    grouped[(r['kind'], r['raw_yield'], r['mask'], r['sweep'])].extend(r['samples'])
contrasts = []
def desc(samples):
    spans = Counter(s['whole_observed_span'] for s in samples)
    peaks = Counter(s['peak_overlapping_trace_spans'] for s in samples)
    vectors = [tuple(v for ts in sorted(s['relative_clocks'].values(), key=lambda a: tuple(a)) for v in ts) for s in samples]
    spread = max(max(v[i] for v in vectors)-min(v[i] for v in vectors) for i in range(len(vectors[0])))
    return dict(samples=len(samples), observed_span_histogram=dict(sorted(spans.items())),
                peak_overlap_histogram=dict(sorted(peaks.items())), canonical_trace_max_within_arm_spread=spread)
for kind in ['cs2rz', 'mov1']:
    for mask in sorted(set(r['mask'] for r in rows)):
        for sweep in [0, 1]:
            arms = {y:grouped[(kind, y, mask, sweep)] for y in [1, 0]}
            assert all(len(v) == 20 for v in arms.values())
            aa = [s['whole_observed_span'] for s in arms[1]]
            bb = [s['whole_observed_span'] for s in arms[0]]
            contrasts.append(dict(kind=kind, mask=mask, sweep=sweep, raw1=desc(arms[1]), raw0=desc(arms[0]),
                                  raw0_minus_raw1_span_envelope=[min(bb)-max(aa), max(bb)-min(aa)]))
compact = dict(status='PASS', configurations=234, ordinary_launches=4680, retained_trace_samples=2340,
               contrasts=contrasts, nop_reference=[dict(mask=m, sweep=s, **desc(v))
                  for (k,y,m,s),v in sorted(grouped.items()) if k=='nop'],
               full_FA_timing_used=False, new_FA_parameters=[], limits=limits)
(p / 'scheduler_writer_summary.json').write_text(json.dumps(compact, indent=2)+'\n')
print('ALL_WRITER_LAUNCHES_INDEPENDENTLY_PASS', launches, flush=True)
for r in contrasts:
    if r['mask'] in [1,17,4369] and r['sweep'] == 0:
        print(json.dumps(r), flush=True)
