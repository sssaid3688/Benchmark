#!/usr/bin/env python3
"""CPU summary of actual smoke exports. Does not import CUDA packages."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from prepare_recompiled_corr_policy import parse_sections

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def elf_sections(raw):
    h = struct.unpack_from('<16sHHIQQQIHHHHHH', raw)
    sections = [struct.unpack_from('<IIQQQQIIQQ', raw, h[6] + i * h[11]) for i in range(h[12])]
    names = sections[h[13]]
    strings = raw[names[4]:names[4] + names[5]]
    return {strings[s[0]:].split(b'\0', 1)[0].decode(): {'type': s[1], 'bytes': s[5],
            'sha256': sha(raw[s[4]:s[4] + s[5]]) if s[1] != 8 else None}
            for s in sections if s[0]}

directory = HERE / 'binary_audit_smoke_v1'
source = json.loads((directory / 'audit.json').read_text(encoding='utf-8'))
rows = {Path(x['source']).stem: x for x in source['rows']}
off, on = rows['s8193_off'], rows['s8193_probe']
baseline_path = HERE.parent / 'lp_ncu_extracted_elf_cpu_v1/baseline.cubin'
baseline = elf_sections(baseline_path.read_bytes())
off_sections = elf_sections((directory / 's8193_off.o.cubin').read_bytes())
different = {name: {'baseline': baseline.get(name), 'off': off_sections.get(name)}
             for name in set(baseline) | set(off_sections) if baseline.get(name) != off_sections.get(name)}
instructions = next(iter(parse_sections((directory / 's8193_probe.o.sass').read_text()).values()))
pairs, missing = [], []
for idx, ins in enumerate(instructions):
    if 'SR_GLOBALTIMER' not in ins['asm']:
        continue
    match = re.match(r'(?:(@!?P\d+) )?CS2R (R\d+), SR_GLOBALTIMERLO', ins['asm'])
    following = instructions[idx + 1:idx + 13]
    stores = [x for x in following if match and x['asm'].startswith((match[1] + ' ' if match[1] else '') + 'STG.E.64 ') and x['asm'].endswith(', ' + match[2])]
    if not stores:
        missing.append(ins)
    else:
        pairs.append({'timer_pc': ins['pc'], 'store_pc': stores[0]['pc'], 'predicate': match[1]})
protected_prefixes = ('UTC', 'UTMA', 'LDTM', 'STTM', 'BAR.', 'SYNCS.', 'WARPSYNC')
old_ops, new_ops = off['functions'][0]['opcodes'], on['functions'][0]['opcodes']
protected = {key: {'off': old_ops.get(key, 0), 'probe': new_ops.get(key, 0)} for key in set(old_ops) | set(new_ops)
             if key.startswith(protected_prefixes)}
record = {'status': 'ACTUAL_EXPORTED_BINARY_CPU_REVIEW', 'GPU_launches': 0,
          'off_all_text_equal_baseline': off['all_text_sections_equal_to_baseline'],
          'off_cubin_equal_baseline': off['exact_cubin_equal_to_baseline'],
          'off_text_sha256': off['functions'][0]['instruction_sha256'],
          'off_baseline_different_sections': different,
          'instructions_off': off['functions'][0]['instruction_count'],
          'instructions_probe': on['functions'][0]['instruction_count'],
          'static_instruction_growth_pct': 100 * (on['functions'][0]['instruction_count'] / off['functions'][0]['instruction_count'] - 1),
          'resources_off_raw': off['resources_raw'], 'resources_probe_raw': on['resources_raw'],
          'local_memory_ops_probe': on['functions'][0]['local_memory_opcodes'],
          'globaltimer_static_count': len(pairs) + len(missing), 'paired_timer_same_predicate_STG_count': len(pairs),
          'unmatched_timers': missing, 'protected_opcode_counts': dict(sorted(protected.items())),
          'ptx_present': on['ptx_present'],
          'limitations': ['Static opcode counts are not dynamic executions or full CFG/handshake equivalence.',
                          'Timer/store pairing alone does not prove every intended boundary stayed fixed.',
                          'REG128 is not proof of identical per-role register behavior or absence of stack traffic.',
                          'Dynamic SMEM and actual launched grid/block require NSYS launch metadata.',
                          'Instrumented samples are not baseline component percentages.']}
(HERE / 'ACTUAL_BINARY_AUDIT.json').write_text(json.dumps(record, indent=2) + '\n')
print(json.dumps({k: record[k] for k in ('off_all_text_equal_baseline', 'off_cubin_equal_baseline',
                'static_instruction_growth_pct', 'globaltimer_static_count', 'paired_timer_same_predicate_STG_count', 'ptx_present')}, indent=2))
print('Changed ELF sections:', list(different))
