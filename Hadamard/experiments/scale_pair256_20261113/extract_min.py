"""Extract only individual GPU main-kernel samples inside formal NVTX ranges."""
import argparse, collections, json, pathlib, re, sqlite3
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('sqlite', nargs='+', type=pathlib.Path)
args = parser.parse_args()
samples = collections.defaultdict(list)
rows = {'shape1': 170496, 'shape2': 510464, 'shape3': 680448}
for path in args.sqlite:
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)
    ranges = db.execute("SELECT start,end,text FROM NVTX_EVENTS WHERE text LIKE 'MEASURE_%' OR text LIKE 'BURST_%'").fetchall()
    assert len(ranges) == 99, (path, len(ranges))
    per_file = collections.Counter()
    for left, right, tag in ranges:
        match = re.fullmatch(r'(MEASURE|BURST)_(shape[123])_(baseline|pair16|pair32)_rep\d+', tag)
        assert match, tag
        mode, shape, variant = match.groups()
        events = db.execute("SELECT k.start,k.end FROM CUPTI_ACTIVITY_KIND_KERNEL k JOIN StringIds n ON n.id=k.shortName WHERE n.value='row_col_rht_gemm_device' AND k.start>=? AND k.end<=?", (left, right)).fetchall()
        assert len(events) == (300 if mode == 'MEASURE' else 1), (tag, len(events))
        for start, end in events:
            samples[(variant, shape)].append({'us': (end-start)/1000, 'start_ns': start,
                'end_ns': end, 'nvtx': tag, 'sqlite': str(path)})
            per_file[(variant, shape)] += 1
    assert len(per_file) == 3 and all(n == 930 for n in per_file.values())
    db.close()
result = {}
for (variant, shape), values in samples.items():
    best = min(values, key=lambda x: x['us'])
    result[variant + '_' + shape] = {'samples': len(values), 'best': best,
        'TBps': rows[shape] * 5120 * 2.5625 / (best['us'] * 1e6)}
print(json.dumps(result, indent=2))
