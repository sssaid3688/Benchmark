"""Host type-layout traffic accounting; never infer cycles from FA duration."""
from pathlib import Path
import csv
import hashlib
import json

p = Path(__file__).resolve().parent
layout = json.loads((p / 'memory_layout_constants.json').read_text())
assert layout['k_scale_bytes'] == layout['v_scale_layout_bytes'] == 512
assert layout['k_data_bytes'] == layout['v_data_bytes'] == 8192
traffic = layout['k_transaction_bytes'] + layout['v_transaction_bytes']
flops = 4 * 128 * 128 * 128
scenarios = []
for bw in (8e12, 7.7e12):
    scenarios.append(dict(
        bandwidth_bytes_per_second=bw,
        assumed_sm_clock_hz=2032e6,
        all_tma_destination_bytes_from_hbm_cycles=traffic * 148 * 2032e6 / bw,
        bandwidth_roof_pflops=flops / traffic * bw / 1e15,
    ))
# Observations are opened only after the traffic and scenario equations above.
with (p / 'ncu_model_q170100_details.csv').open(encoding='utf-8-sig') as f:
    rows = list(csv.DictReader(f))
selected = [
    {k: r.get(k) for k in ('Section Name', 'Metric Name', 'Metric Unit', 'Metric Value')}
    for r in rows
    if any(s in r.get('Metric Name', '').lower()
           for s in ('memory throughput', 'dram', 'l2 hit', 'l2 cache throughput'))
]
result = dict(
    status='type constants verified; memory roofline scenarios, not a fitted FA model',
    source_sha256=hashlib.sha256((p / 'memory_layout_dump.cu').read_bytes()).hexdigest(),
    constants=layout,
    per_sm_kv_tile_tma_destination_bytes=traffic,
    flops_per_tma_destination_byte=flops / traffic,
    scenarios=scenarios,
    official_bandwidth_reference='https://docs.nvidia.com/enterprise-reference-architectures/hgx-ai-factory/latest/components.html',
    observations=selected,
    limitations=[
        'TMA destination bytes are not mandatory DRAM bytes: cache reuse and multicast can reduce off-chip traffic.',
        'These scenarios exclude amortized Q/O traffic, descriptor/local spill traffic, transaction inefficiency and tails.',
        'Up to 8 TB/s is a published reference, not a measured sustained bandwidth guarantee for this board.',
        'Small observed HBM throughput does not rule out memory-path latency, TMA or shared-memory bottlenecks.',
        'No complete FA duration or measured FA cycles used to derive theoretical cycles.',
    ],
)
(p / 'memory_resource_audit.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result, indent=2))
