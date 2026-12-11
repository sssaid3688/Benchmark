#!/usr/bin/env python3
"""CPU-only decoder for the independent softmax0 five-boundary v2 probe."""
import argparse
import csv
import json
from pathlib import Path

EVENTS = ['S_wait_before', 'S_wait_after', 'P_published', 'rowsum_done_emptywait_before', 'emptywait_after']

def decode(data, requested_mode=None):
    errors, rows = [], []
    mode = requested_mode or data.get('mode', 'probe')
    shape = data.get('shape', [])
    shape_ok = len(shape) == 4 and shape[:2] == [1, 40] and shape[3] == 128 and type(shape[2]) is int and shape[2] > 0
    if not shape_ok:
        errors.append('shape must be [1,40,S,128]')
    n = (shape[2] + 127) // 128 if shape_ok else 0
    windows = data.get('windows')
    if windows != [[8, 16], [n - 16, n - 8]]:
        errors.append('windows differ from v2 fixed early/late 8-step layout')
    expected = mode == 'probe' and n >= 32
    if data.get('capture_expected') != expected:
        errors.append('capture_expected does not match mode/shape')
    if data.get('events') != {'softmax0': EVENTS}:
        errors.append('wrong v2 event schema')
    values = data.get('probe', [])
    if len(values) != 80 or any(type(x) is not int or x < 0 or x >= 2 ** 63 for x in values):
        errors.append('probe must contain exactly 80 nonnegative signed-int64 integers')
    if not errors:
        if not expected and any(values):
            errors.append('inactive probe must be zero')
        for window in range(2):
            for step in range(8):
                block = values[(window * 8 + step) * 5:(window * 8 + step + 1) * 5]
                if expected and (min(block) <= 0 or block != sorted(block)):
                    errors.append(f'missing or unordered event window{window} step{step}')
                for slot, value in enumerate(block):
                    rows.append({'role': 'softmax0', 'window': window, 'step': windows[window][0] + step,
                                 'slot': slot, 'event': EVENTS[slot], 'timestamp_ns': value})
    return rows, {'pass': not errors, 'errors': errors, 'mode': mode, 'capture_expected': expected,
                  'shape': shape, 'time_unit': 'ns', 'proves_baseline_timing': False}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('input', type=Path)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    data = json.loads(args.input.read_text(encoding='utf-8'))
    rows, result = decode(data)
    args.output.mkdir(parents=True)
    (args.output / 'validation.json').write_text(json.dumps(result, indent=2) + '\n')
    with (args.output / 'timestamps.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['role', 'window', 'step', 'slot', 'event', 'timestamp_ns'])
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(result))
    if not result['pass']:
        raise RuntimeError('invalid probe data')

if __name__ == '__main__':
    main()
