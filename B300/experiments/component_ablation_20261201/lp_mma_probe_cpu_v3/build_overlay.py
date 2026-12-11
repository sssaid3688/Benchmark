"""CPU-only, pinned four-parent MMA-warp six-boundary probe builder."""
import ast
from collections import Counter
import difflib
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
P = HERE.parent
BASE = P / 'lp_timeline_probe_cpu_v2/base_builder_snapshot.py'
assert hashlib.sha256(BASE.read_bytes()).hexdigest() == '3cb10c323cc7ffdecd0ed0613494fbda75dc97fdcdb6f8cc23605d7a50e87fa3'
spec = importlib.util.spec_from_file_location('mma_probe_base', BASE)
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
one, region = base.one, base.region
PARENTS = {
    'native': ('lp_native_wait_cpu_v1', '7324ed3779d0c53ab3acc7a501f0c5379a119701d3bf88598024afe0179fbf28'),
    'diagnostic': ('lp_mma_wait_cpu_v1', 'ab7c4e7c7ae0cd2593e2b7f1a7e00a1ec9f4e9a58d91c9c240102c7d681ba59a'),
}
HELPER = '''    @cute.jit
    def _mma_probe_index(self, j, work_block, head_idx, batch_idx):
        index = Int32(-1)
        if const_expr(self.timeline_probe_enabled and self.timeline_probe_n >= 32):
            if (cute.arch.thread_idx()[0] == 384 and cute.arch.block_idx()[0] == 0
                    and work_block == 0 and head_idx == 0 and batch_idx == 0):
                if j >= 8 and j < 16:
                    index = (j - 8) * 6
                elif j >= self.timeline_probe_n - 16 and j < self.timeline_probe_n - 8:
                    index = (8 + j - (self.timeline_probe_n - 16)) * 6
        return index

    @cute.jit
    def _mma_probe_stamp(self, mProbe, index, slot):
        if const_expr(self.timeline_probe_enabled and self.timeline_probe_n >= 32):
            if index >= 0:
                mProbe[index + slot] = cute.arch.globaltimer()

'''

def stamp(indent, stage, slot):
    return (' ' * indent + f'if const_expr(stage == {stage}):\n'
            + ' ' * (indent + 4) + f'self._mma_probe_stamp(mProbe, probe_index, {slot})\n')

def patch_kernel(s):
    s = one(s, 'class FlashAttentionForwardSm100:\n',
            'class FlashAttentionForwardSm100:\n    timeline_probe_enabled = False\n    timeline_probe_n = 0\n')
    s = one(s, '        # Always keep stream as the last parameter',
            '        mProbe: Optional[cute.Tensor] = None,\n        # Always keep stream as the last parameter')
    s = one(s, '            head_divmod,\n        ).launch(', '            head_divmod,\n            mProbe,\n        ).launch(')
    def route(x):
        x = one(x, '        head_divmod=None,\n', '        head_divmod=None,\n        mProbe=None,\n')
        a = x.index('self.mma(')
        b = x.index('                tile_scheduler=tile_scheduler,\n', a) + len('                tile_scheduler=tile_scheduler,\n')
        return x[:b] + '                mProbe=mProbe,\n' + x[b:]
    s = region(s, 'kernel', route)
    s = region(s, 'mma', base.add_arg)
    def mma(x):
        a = x.index('                for i in cutlass.range(block_loop_count, unroll=1):')
        b = x.index('                    if const_expr(self.external_mx):\n                        s_full_producer_phase ^= 1', a)
        t = x[a:b]
        old = '                for i in cutlass.range(block_loop_count, unroll=1):\n'
        t = one(t, old, old + '                    probe_index = self._mma_probe_index(i + 1, m_block, head_idx, batch_idx)\n')
        old = '                        pipeline_s_p_o.producer_acquire_w_index_phase(stage, P_full_O_rescaled_phase)\n'
        t = one(t, old, stamp(24, 1, 1) + old + stamp(24, 1, 2))
        old = '                        # GEMM_QK0i (Q0 * Ki -> S0)\n'
        t = one(t, old, stamp(24, 1, 3) + old)
        old = '                                cute.copy(\n                                    tiled_copy_sfq,'
        t = one(t, old, stamp(32, 1, 4) + old)
        old = '                        pipeline_s_p_o.producer_commit_w_index(stage)\n'
        t = one(t, old, old + stamp(24, 0, 0))
        old = '                        # End of GEMM_QK0i (Q0 * Ki -> S0)\n'
        t = one(t, old, stamp(24, 1, 5) + old)
        return x[:a] + t + x[b:]
    s = region(s, 'mma', mma)
    return one(s, '    @cute.jit\n    def __call__(', HELPER + '    @cute.jit\n    def __call__(')

def functions(text):
    return {n.name: ast.dump(n, include_attributes=False) for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef)}

def main():
    out = HERE / 'overlay_v1'
    assert not out.exists()
    out.mkdir()
    records = {}
    for kind, (directory, digest) in PARENTS.items():
        root = P / directory / 'overlay_v1'
        assert base.sha(root / 'manifest.json') == digest
        pm = json.loads((root / 'manifest.json').read_text())
        for arm in ('control', 'defer_qk0_wait'):
            name = kind + '_' + arm
            source = root / arm / 'lp_fa4'
            files = {f.relative_to(source).as_posix(): base.sha(f) for f in source.rglob('*.py')}
            assert files == pm['arms'][arm]['files']
            dest = out / name / 'lp_fa4'
            shutil.copytree(source, dest, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
            transformed = {}
            for filename in ('flash_fwd_sm100.py', 'interface.py', 'mxfp8.py'):
                old = (source / 'cute' / filename).read_text(encoding='utf-8')
                if filename == 'flash_fwd_sm100.py':
                    new = patch_kernel(old)
                    f0, f1 = functions(old), functions(new)
                    changed = [n for n in f0 if f0[n] != f1[n]]
                    assert changed == ['__call__', 'kernel', 'mma'], changed
                    # New call arguments are only on __call__/kernel plumbing;
                    # all original MMA calls and operands must be retained.
                    def calls(text):
                        node = next(n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef) and n.name == 'mma')
                        return Counter(ast.dump(n, include_attributes=False) for n in ast.walk(node) if isinstance(n, ast.Call)
                                       and ast.unparse(n.func) not in ('self._mma_probe_index', 'self._mma_probe_stamp', 'const_expr'))
                    assert calls(old) == calls(new)
                elif filename == 'interface.py':
                    new = base.patch_interface(old).replace('48 * 128', '32 * 128').replace('3072', '96').replace('"timeline_v1"', '"timeline_mma_v3"')
                else:
                    new = base.patch_mxfp8(old)
                ast.parse(new)
                (dest / 'cute' / filename).write_text(new, encoding='utf-8', newline='\n')
                transformed[filename] = base.sha(dest / 'cute' / filename)
                (out / name / (filename + '.patch')).write_text(''.join(difflib.unified_diff(old.splitlines(True), new.splitlines(True))), encoding='utf-8', newline='\n')
            records[name] = dict(parent=str(source), parent_manifest_sha256=digest, parent_files=files,
                                 files={f.relative_to(dest).as_posix():base.sha(f) for f in dest.rglob('*.py')},
                                 changed_functions=changed, original_mma_call_multiset_identical=True,
                                 native_FA_math=kind == 'native')
    record = dict(status='CPU_MMA_PROBE_SOURCE_READY_RUNTIME_UNTESTED', builder_sha256=base.sha(__file__),
                  base_builder_sha256=base.sha(BASE), arms=records, buffer_words=96,
                  selection='CTA0 m_block0/head0/batch0 tid384', windows=['j8:16', 'jN-16:N-8'],
                  steps='new QK j=i+1; same loop PV consumes j-1', events=['A','B','C','D','E','F'])
    (out / 'manifest.json').write_text(json.dumps(record, indent=2)+'\n')
    print(json.dumps(dict(status=record['status'], arms=list(records), manifest_sha256=base.sha(out/'manifest.json'))))

if __name__ == '__main__':
    main()
