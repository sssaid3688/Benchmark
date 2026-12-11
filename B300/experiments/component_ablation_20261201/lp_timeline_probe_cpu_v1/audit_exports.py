#!/usr/bin/env python3
"""Pure CPU extraction/disassembly of already-exported timeline objects."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from extract_lp_ncu_cubin import extract
from prepare_recompiled_corr_policy import parse_sections, encode, opcode

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input', type=Path, required=True)
    p.add_argument('--out-dir', type=Path, required=True)
    p.add_argument('--baseline-cubin', type=Path)
    p.add_argument('--cuobjdump', default='/usr/local/cuda/bin/cuobjdump')
    args = p.parse_args()
    if args.out_dir.exists():
        raise FileExistsError(args.out_dir)
    args.out_dir.mkdir(parents=True)
    baseline = args.baseline_cubin.read_bytes() if args.baseline_cubin else None
    baseline_sections = None
    if baseline:
        _, evidence = extract(baseline)
        baseline_sections = [x['sha256'] for x in evidence['text_sections']]
    records = []
    for source in sorted(args.input.rglob('*.o')):
        key = str(source.relative_to(args.input)).replace('/', '__')
        cubin, extraction = extract(source.read_bytes())
        path = args.out_dir / (key + '.cubin')
        path.write_bytes(cubin)
        outputs = {}
        for kind, switch in [('sass', '--dump-sass'), ('resources', '--dump-resource-usage'), ('ptx', '--dump-ptx')]:
            result = subprocess.run([args.cuobjdump, switch, str(path)], text=True, capture_output=True)
            (args.out_dir / (key + '.' + kind)).write_text(result.stdout, encoding='utf-8')
            (args.out_dir / (key + '.' + kind + '.stderr')).write_text(result.stderr, encoding='utf-8')
            if result.returncode:
                raise RuntimeError((source, kind, result.returncode, result.stderr))
            outputs[kind] = result.stdout
        functions = parse_sections(outputs['sass'])
        fs = []
        for name, instructions in functions.items():
            ops = Counter(opcode(i) for i in instructions)
            timer = [i for i, ins in enumerate(instructions) if 'GLOBALTIMER' in ins['asm'].upper()]
            neighborhoods = []
            for pos in timer:
                neighborhoods.append(instructions[max(0, pos - 8):pos + 13])
            (args.out_dir / (key + '.timer_neighborhoods.json')).write_text(json.dumps(neighborhoods, indent=2) + '\n')
            fs.append({'function': name, 'instruction_count': len(instructions),
                       'instruction_sha256': sha(encode(instructions)),
                       'opcodes': dict(sorted(ops.items())), 'globaltimer_static_count': len(timer),
                       'globaltimer_pcs': [instructions[i]['pc'] for i in timer],
                       'local_memory_opcodes': {k: v for k, v in ops.items() if k.startswith(('LDL', 'STL'))},
                       'global_store_opcodes': {k: v for k, v in ops.items() if k.startswith('STG')}})
        records.append({'source': str(source), 'object_bytes': source.stat().st_size,
                        'object_sha256': sha(source.read_bytes()), 'cubin_sha256': sha(cubin),
                        'cubin_bytes': len(cubin), 'extraction': extraction,
                        'exact_cubin_equal_to_baseline': cubin == baseline if baseline else None,
                        'all_text_sections_equal_to_baseline': [x['sha256'] for x in extraction['text_sections']] == baseline_sections if baseline else None,
                        'resources_raw': outputs['resources'],
                        'ptx_present': '.entry' in outputs['ptx'], 'functions': fs})
    result = {'status': 'CPU_BINARY_AUDIT', 'input': str(args.input), 'gpu_launches': 0,
              'baseline_cubin_sha256': sha(baseline) if baseline else None, 'rows': records}
    (args.out_dir / 'audit.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({'status': result['status'], 'objects': len(records), 'output': str(args.out_dir)}))

if __name__ == '__main__':
    main()
