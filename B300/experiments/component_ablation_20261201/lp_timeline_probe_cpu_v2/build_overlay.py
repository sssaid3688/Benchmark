#!/usr/bin/env python3
"""Pinned CPU builder: softmax0 only, five boundaries, 8 early + 8 late steps."""
import ast
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import base_builder_snapshot as base

if hashlib.sha256(Path(base.__file__).read_bytes()).hexdigest() != '3cb10c323cc7ffdecd0ed0613494fbda75dc97fdcdb6f8cc23605d7a50e87fa3':
    raise RuntimeError('v1 builder snapshot checksum changed')

original_kernel, original_interface = base.patch_kernel, base.patch_interface
HELPER = '''    @cute.jit
    def _timeline_index(self, n_block, work_block, head_idx, batch_idx):
        # Compute selection once per softmax step, not once per boundary.
        index = Int32(-1)
        if const_expr(self.timeline_probe_enabled and self.timeline_probe_n >= 32):
            if (cute.arch.thread_idx()[0] == 0 and cute.arch.block_idx()[0] == 0
                    and work_block == 0 and head_idx == 0 and batch_idx == 0):
                j = self.timeline_probe_n - 1 - n_block
                if j >= 8 and j < 16:
                    index = (j - 8) * 5
                elif j >= self.timeline_probe_n - 16 and j < self.timeline_probe_n - 8:
                    index = (8 + j - (self.timeline_probe_n - 16)) * 5
        return index

    @cute.jit
    def _timeline_stamp_v2(self, mProbe, index, slot):
        if const_expr(self.timeline_probe_enabled and self.timeline_probe_n >= 32):
            if index >= 0:
                mProbe[index + slot] = cute.arch.globaltimer()

'''

def patch_kernel(s):
    text = original_kernel(s)
    text = base.one(text, base.HELPER, HELPER)
    text = ''.join(line for line in text.splitlines(keepends=True) if 'self._timeline_stamp(mProbe,' not in line)
    def softmax(t):
        old = '        # Wait for Si\n'
        t = base.one(t, old, '        probe_index = self._timeline_index(n_block, m_block // self.q_stage, head_idx, batch_idx)\n' + old)
        old = '        pipeline_s_p_o.consumer_wait_w_index_phase(stage, mma_si_consumer_phase)\n'
        t = base.one(t, old, '        self._timeline_stamp_v2(mProbe, probe_index, 0)\n' + old + '        self._timeline_stamp_v2(mProbe, probe_index, 1)\n')
        old = '        if const_expr(self.unroll_kv):\n            softmax.update_row_sum(tSrS_t2r.load(), acc_scale, is_first)\n'
        t = base.one(t, old, '        self._timeline_stamp_v2(mProbe, probe_index, 2)\n' + old)
        old = '        pipeline_sm_stats.producer_acquire_w_index_phase(stage, sm_stats_producer_phase)\n'
        t = base.one(t, old, '        self._timeline_stamp_v2(mProbe, probe_index, 3)\n' + old + '        self._timeline_stamp_v2(mProbe, probe_index, 4)\n')
        return t
    return base.region(text, 'softmax_step', softmax)

def patch_interface(s):
    return original_interface(s).replace('48 * 128', '32 * 128').replace('3072', '80').replace('"timeline_v1"', '"timeline_softmax0_v2"')

base.patch_kernel = patch_kernel
base.patch_interface = patch_interface
def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source-package', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args = p.parse_args()
    source, output = args.source_package.resolve(), args.output.resolve()
    if output.exists():
        raise FileExistsError(output)
    texts = {}
    for name, digest in base.EXPECTED.items():
        path = source / 'cute' / name
        if base.sha(path) != digest:
            raise RuntimeError('pinned source mismatch: ' + str(path))
        transform = {'flash_fwd_sm100.py': patch_kernel, 'interface.py': patch_interface, 'mxfp8.py': base.patch_mxfp8}[name]
        text = transform(path.read_text(encoding='utf-8'))
        ast.parse(text)
        texts[name] = text
    shutil.copytree(source, output / 'lp_fa4', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    for name, text in texts.items():
        (output / 'lp_fa4/cute' / name).write_text(text, encoding='utf-8', newline='\n')
    record = {'status': 'CPU_PATCH_AST_PASS_RUNTIME_UNTESTED', 'source_package': str(source),
              'original_sha256': base.EXPECTED,
              'patched_sha256': {name: base.sha(output / 'lp_fa4/cute' / name) for name in texts},
              'builder_sha256': base.sha(__file__), 'base_builder_sha256': base.sha(base.__file__),
              'buffer_words': 80, 'roles': ['softmax0'], 'shape': [1, 2, 8, 5],
              'windows': ['8:16', 'N-16:N-8'], 'selected': 'CTA0 work m0/head0/batch0 tid0',
              'gpu_run': False, 'perturbation_not_yet_measured': True}
    (output / 'manifest.json').write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(record, indent=2))

if __name__ == '__main__':
    main()
