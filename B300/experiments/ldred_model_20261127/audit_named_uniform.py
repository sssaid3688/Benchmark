"""Audit loaded native BRA.U, exact branch targets, clocks, and dynamic counts."""
from pathlib import Path
import csv,hashlib,json,re
p=Path(__file__).resolve().parent
patch=json.loads((p/'named_uniform_patch_audit.json').read_text())
def norm(x):return ' '.join(x.replace('.reuse','').rstrip(';').split())
def num(x):return int(x.replace(',',''))
outputs=[];hashes={}
for tag,gate in [('p_control',1),('p_control',0),('u_not_taken',1),('u_taken',0)]:
    module=p/f'named_uniform_{tag}.cubin'
    assert hashlib.sha256(module.read_bytes()).hexdigest()==patch['variants'][tag]['sha256']
    static={int(m[1],16):m[2].strip() for m in re.finditer(r'/\*([0-9a-f]+)\*/\s+([^;]+);',(p/f'named_uniform_{tag}.sass').read_text())}
    f=p/f'ncu_named_uniform_{tag}_gate{gate}_try0.source.csv';hashes[f.name]=hashlib.sha256(f.read_bytes()).hexdigest()
    rows={};header=None;names=[]
    for row in csv.reader(f.open()):
        if row and row[0]=='Kernel Name':names.append(row[1])
        elif row and row[0]=='Address':header=row
        elif row and row[0].startswith('0x') and header:rows[int(row[0],16)]=dict(zip(header,row))
    assert len(set(names))==1 and 'named_uniform' in names[0]
    base=min(rows);actual={pc-base:r for pc,r in rows.items()}
    pcs=[int(patch[k],16) for k in ['start_pc','bar_pc','branch_pc','true_clock_pc','false_clock_pc']]
    for pc in pcs+[pcs[0]-16,pcs[-1]+16]:
        got=norm(actual[pc]['Source']);expected=norm(static[pc])
        if 'BRA' in expected:
            got=re.sub(r'0x([0-9a-f]+)',lambda m:hex(int(m[1],16)-base),got)
        assert got==expected,(tag,gate,hex(pc),got,expected)
    expected_counts=[1024,1024,1024,1024 if gate else 0,0 if gate else 1024]
    for pc,expected in zip(pcs,expected_counts):assert num(actual[pc]['Instructions Executed'])==expected
    logs=p/f'named_uniform_{tag}_try0.log'
    attrs=re.search(r'STATIC_SHARED=(\d+) DYNAMIC_SHARED=(\d+) REGISTERS=(\d+)',logs.read_text());assert attrs
    static_bytes,dynamic_bytes,registers=map(int,attrs.groups())
    assert static_bytes+dynamic_bytes==179632
    results=json.loads((p/f'named_uniform_{tag}_try0.results.json').read_text())
    assert len(results)==(30 if tag=='p_control' else 15)
    assert all(r['samples']==1180 and r['prearrival_end_count']==0 for r in results)
    outputs.append(dict(variant=tag,gate=gate,loaded_region_matches=True,branch=static[pcs[2]],
        barrier_executions=1024,branch_executions=1024,live_end_clock_executions=1024,dead_end_clock_executions=0,
        static_shared_bytes=static_bytes,dynamic_shared_bytes=dynamic_bytes,registers=registers))
result=dict(status='PASS',kernels=outputs,source_hashes=hashes,profiling_time_used=False,
    full_fa_time_used=False,all_60_runtime_configs_correct=True,
    conclusion='Both fixed-uniform branch outcomes gate the subsequent instruction until all participating warps arrive',
    limits=['Does not identify the issue cycle of BRA.U itself',
        'Fixed UP predicates; no claim about variable-UP predicate latency',
        'Native FA mapping is a declared transfer assumption; only zero-delay BAR-to-post-BRA edges justified'])
(p/'named_uniform_loaded_audit.json').write_text(json.dumps(result,indent=2))
print('NAMED_UNIFORM_LOADED_CODE_COUNTS_AND_DATA_PASS',len(outputs))
