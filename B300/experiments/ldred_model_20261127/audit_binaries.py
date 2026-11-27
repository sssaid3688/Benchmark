#!/usr/bin/env python3
from collections import Counter
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

out=Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/ldred_model_20261127')
parser=argparse.ArgumentParser()
parser.add_argument('--mask',choices=['ResidualMask','NoMask'],default='ResidualMask')
args=parser.parse_args()
suffix='' if args.mask=='ResidualMask' else '_nomask'
bindir=Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8')
summary={}
for arm in ['ldred32','load32_max','load64_max']:
    exe=bindir/('b300_fa_'+arm)
    sass=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(exe)],text=True)
    sections=sass.split('Function :')[1:]
    selected=[s for s in sections if args.mask in s.splitlines()[0] and
              'IndividualTileScheduler' in s.splitlines()[0] and 'VariableLength' not in s.splitlines()[0] and
              'Sm100FmhaFwdKernel' in s.splitlines()[0]]
    assert len(selected)==1, [s.splitlines()[0] for s in selected]
    code=selected[0]
    (out/(arm+suffix+'.sass')).write_text(code)
    insts=re.findall(r'/\*[0-9a-f]+\*/\s+((?:@!?[A-Z0-9]+\s+)?[^;]+);',code)
    counts=Counter(re.sub(r'^@!?[A-Z0-9]+\s+','',s).split()[0] for s in insts)
    ptx=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-ptx',str(exe)],text=True)
    # Embedded PTX contains all instantiations: save it as evidence, count only the selected entry.
    (out/(arm+'.ptx')).write_text(ptx)
    name=code.splitlines()[0].strip()
    start=ptx.find('.entry '+name+'(')
    assert start>=0,name
    end=ptx.find('.entry ',start+1)
    p=ptx[start:end if end>=0 else len(ptx)]
    loads=Counter(re.findall(r'tcgen05\.ld[^\s{]+',p))
    resources=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-resource-usage',str(exe)],text=True)
    (out/(arm+'.resources')).write_text(resources)
    summary[arm]={'instructions':len(insts),'sass_counts':dict(counts),'ptx_load_counts':dict(loads),
                  'sha256':hashlib.sha256(exe.read_bytes()).hexdigest(),'function':name}
    print(arm,'insts',len(insts),'loads',dict(loads))
    print({k:v for k,v in counts.items() if any(pat in k for pat in ['LDTM','STTM','MUFU','F2FP','FFMA','FADD','FMNMX','UTMMA','UTCCP','LDL','STL'])})
assert any('ld.red' in k for k in summary['ldred32']['ptx_load_counts'])
for arm in ['load32_max','load64_max']:
    assert not any('ld.red' in k for k in summary[arm]['ptx_load_counts'])
(out/('binary_audit'+suffix+'.json')).write_text(json.dumps(summary,indent=2))
