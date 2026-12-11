#!/usr/bin/env python3
"""CPU-only structural audit and decoder contract checks. No device imports."""
import argparse
import ast
from collections import Counter
import importlib.util
import json
from pathlib import Path

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def calls(text):
    def name(node):
        if isinstance(node, ast.Call):
            return name(node.func) + '(...)'
        if isinstance(node, ast.Attribute):
            return name(node.value) + '.' + node.attr
        return ast.unparse(node)
    return Counter(name(x.func) for x in ast.walk(ast.parse(text)) if isinstance(x, ast.Call))

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source-package', type=Path, required=True)
    p.add_argument('--overlay', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    here = Path(__file__).resolve().parent
    driver = load('probe_driver_cpu_only', here / 'run_probe.py')
    decoder = load('probe_decoder_cpu_only', here / 'decode_probe.py')
    old = calls((args.source_package / 'cute/flash_fwd_sm100.py').read_text(encoding='utf-8'))
    new = calls((args.overlay / 'lp_fa4/cute/flash_fwd_sm100.py').read_text(encoding='utf-8'))
    # All pre-existing device call sites retain exactly the original static count,
    # except pure probe control primitives intentionally used in the new helper.
    permitted = {'const_expr', 'cutlass.range_constexpr', 'Int32', 'Int64',
                 'cute.arch.thread_idx', 'cute.arch.block_idx'}
    mismatch = {key: {'before': value, 'after': new[key]} for key, value in old.items()
                if key not in permitted and value != new[key]}
    additions = {key: value - old[key] for key, value in new.items() if value != old[key]}
    assert not mismatch, mismatch
    assert new['cute.arch.globaltimer'] == 1
    assert new['self._timeline_stamp'] == 30
    fixtures = []
    for s, enabled in ((127, True), (129, True), (257, True), (8193, False), (8193, True), (170100, True), (510300, True)):
        n = (s + 127) // 128
        active = enabled and n >= 48
        data = {'shape': [1, 40, s, 128], 'mode': 'probe' if enabled else 'off',
                'capture_expected': active, 'windows': [[8, 24], [n - 24, n - 8]],
                'events': driver.EVENTS, 'probe': [0] * 3072,
                'selection': {'cta': 0, 'm_block': 0, 'head': 0, 'batch': 0}}
        if active:
            for role_index, role in enumerate(driver.ROLES):
                for window in range(2):
                    for step in range(16):
                        for slot, label in enumerate(driver.EVENTS[role]):
                            index = ((role_index * 2 + window) * 16 + step) * 16 + slot
                            if label is not None:
                                data['probe'][index] = step % 2 if role.startswith('corr') and slot == 15 else 2 ** 54 + index
        _, result = decoder.decode(data)
        assert result['pass'], result
        fixtures.append({'sequence': s, 'enabled': enabled, 'capture_expected': active, 'pass': True})
    record = {'status': 'CPU_PASS_RUNTIME_UNTESTED', 'call_count_mismatches': mismatch,
              'new_or_changed_static_call_counts': additions, 'decoder_fixtures': fixtures,
              'limitations': ['Static call counts do not prove ordering, CFG, generated code, runtime precision, or zero perturbation.',
                              'No GPU libraries imported; no CUDA/JIT execution.']}
    args.output.write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(record, indent=2))

if __name__ == '__main__':
    main()
