"""Audit omitted load work and wait semantics; never infer FA latency from NCU counts."""
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from sass_schedule import read

ROOT = Path(__file__).resolve().parent
SASS = ROOT / 'ldred32.sass'
instructions = {i['pc']: i for i in read(SASS)}
load = [i for pc, i in instructions.items() if 0xe340 <= pc < 0xf900]
assert len(load) == 348 and '0xe340' in load[-1]['asm']
opcodes = Counter(i['asm'].split()[0] for i in load)
assert sum('PHASECHK' in i['asm'] for i in load) == 8
assert sum('UTMALDG.' in i['asm'] for i in load) == 16

def source(name):
    p = ROOT / 'source' / name
    if not p.exists():
        subdir = 'arch' if name == 'barrier.h' else 'pipeline'
        p = ROOT.parents[2] / 'cutlass/include/cutlass' / subdir / name
    return p.read_text(), hashlib.sha256(p.read_bytes()).hexdigest()

sm100, h100 = source('sm100_pipeline.hpp')
sm90, h90 = source('sm90_pipeline.hpp')
barrier, hb = source('barrier.h')
umma = sm100[sm100.index('class PipelineUmmaAsync {'):]
umma = umma[:umma.index('private:', umma.index('// Consumer APIs'))]
assert 'impl_.consumer_wait(state, barrier_token);' in umma
pa = sm90[sm90.index('class PipelineAsync {'):]
assert 'consumer_wait(state.index(), state.phase(), barrier_token);' in pa
token_wait = pa[pa.index('void consumer_wait(uint32_t stage, uint32_t phase, ConsumerToken barrier_token)'):]
token_wait = token_wait[:token_wait.index('\n  }') + 4]
assert 'full_barrier_ptr_[stage].wait(phase);' in token_wait
assert 'test_wait' not in token_wait
bwait = barrier[barrier.index('static void wait(ValueType const*'):]
bwait = bwait[:bwait.index('\n  }') + 4]
assert 'mbarrier.try_wait.parity.shared::cta.b64' in bwait
assert '0x989680' in bwait

p = ROOT / 'ncu_model_instruction_source.csv'
raw = list(csv.reader(p.open(newline='')))
header = next(r for r in raw if r[:2] == ['Address', 'Source'])
rows = [dict(zip(header, r)) for r in raw
        if len(r) == len(header) and r[0].startswith('0x')]
base = int(rows[0]['Address'], 16)
rows = {int(r['Address'], 16) - base: r for r in rows}
fields = ['Source', 'Instructions Executed', 'Thread Instructions Executed',
          'Predicated-On Thread Instructions Executed', 'L2 Theoretical Sectors Local']
pcs = [0x2820, 0x7c60, 0x7c90, 0x7d50, 0x7d60, 0x7d70, 0x9b90,
       0xe340, 0xe380, 0xe3a0, 0xe680, 0xf8f0, 0xfa60, 0xfeb0]
counts = {hex(pc): {k: rows[pc][k] for k in fields} for pc in pcs}
q_clusters = 16 * ((170100 + 255) // 256)
steady_kv = (170100 + 127) // 128 - 1
assert q_clusters == 10640 and steady_kv == 1328
assert int(rows[0xe340]['Instructions Executed']) == 2 * q_clusters * steady_kv // 4
assert int(rows[0x2820]['Instructions Executed']) == q_clusters * steady_kv
assert int(rows[0x7c60]['Instructions Executed']) == 8 * q_clusters * steady_kv
assert int(rows[0xfa60]['Instructions Executed']) == 0
result = dict(
    status='audited static work and call chain; NCU counts diagnostic only',
    sass_sha256=hashlib.sha256(SASS.read_bytes()).hexdigest(),
    source_sha256=dict(sm100_pipeline=h100, sm90_pipeline=h90, barrier=hb),
    source_export_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
    load_loop=dict(start='0xe340', end_exclusive='0xf900', kv_unroll=4,
                   warp_instructions=348, warp_instructions_per_kv=87,
                   encoded_stall_sum=sum(max(1, i['stall']) for i in load),
                   opcodes=dict(opcodes)),
    source_call_chain=[
        'PipelineUmmaAsync::consumer_wait(state, default WaitAgain)',
        'PipelineAsync::consumer_wait(state, token)',
        'PipelineAsync::consumer_wait(index, phase, token)',
        'ClusterBarrier::wait(phase)',
        'mbarrier.try_wait.parity.shared::cta.b64 with 0x989680 hint'],
    rejected_hypothesis='Native first check is a test_wait overload, unlike the gate probe. The actual called overload forwards to wait/try_wait; unused two-argument private overload is irrelevant.',
    native_first_checks={hex(pc): instructions[pc] for pc in [0x7d20, 0x9b30]},
    ncu_source_counts=counts,
    diagnostic_first_false_fractions={hex(pc):
        int(rows[pc]['Predicated-On Thread Instructions Executed']) /
        int(rows[pc]['Thread Instructions Executed']) for pc in [0x7c90, 0x7d50, 0x9b90]},
    diagnostic_rescale_fraction=int(rows[0x7d70]['Instructions Executed']) /
                               int(rows[0x7c60]['Instructions Executed']),
    interpretation_limits=[
        'Native source has an unused test_wait overload; actual overload resolution is audited above.',
        'First-false fractions belong to the profiled replay, not uninstrumented native FA.',
        'NCU source counters mostly use SASS patching; synchronization-sensitive branches may respond to instrumentation.',
        'Deterministic tile/unroll counts corroborate static work; branch fractions are NOT hardware latency parameters.',
        'Do not multiply these fractions by a retry latency to fit the FA duration.',
        'Load issue work is included in a separate resource bound; no TMA/local-memory latency is inferred here.',
    ],
    nvidia_profiling_reference='https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html#source-metrics',
    nvidia_overhead_reference='https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html#overhead',
)
(ROOT / 'load_wait_path_audit.json').write_text(json.dumps(result, indent=2), newline='\n')
print(json.dumps({k: result[k] for k in ['status', 'load_loop', 'rejected_hypothesis',
      'diagnostic_first_false_fractions', 'diagnostic_rescale_fraction']}, indent=2))
