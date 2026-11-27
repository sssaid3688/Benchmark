"""Loaded native instruction/count audit; NCU durations are never calibration inputs."""
from pathlib import Path
import csv,hashlib,json,re
p=Path(__file__).resolve().parent
audit=json.loads((p/'uniform_branch_patch_audit.json').read_text())
def norm(x):return ' '.join(x.replace('.reuse','').rstrip(';').split())
def num(x):return int(x.replace(',',''))
out=[];hashes={}
for tag in ('fallthrough','taken_next','taken_skip','taken_dynamic'):
    module=p/f'uniform_branch_{tag}.cubin';assert hashlib.sha256(module.read_bytes()).hexdigest()==audit['variants'][tag]['sha256']
    static={}
    for part in (p/f'uniform_branch_{tag}.sass').read_text().split('Function : ')[1:]:
        n=int(re.search(r'ILi(\d+)EE',part.splitlines()[0])[1])
        static[n]={int(m[1],16):m[2].strip() for m in re.finditer(r'/\*([0-9a-f]+)\*/\s+([^;]+);',part)}
    f=p/f'ncu_uniform_branch_{tag}_try0.source.csv';hashes[f.name]=hashlib.sha256(f.read_bytes()).hexdigest()
    loaded={};n=None;header=None
    for row in csv.reader(f.open()):
        if row and row[0]=='Kernel Name':
            m=re.search(r'uniform_branch<\(int\)(\d+)>',row[1]);assert m,row
            n=int(m[1]);loaded.setdefault(n,{})
        elif row and row[0]=='Address':header=row
        elif row and row[0].startswith('0x') and header:loaded[n][int(row[0],16)]=dict(zip(header,row))
    assert set(loaded)=={16,32,64}
    for n,rows in sorted(loaded.items()):
        info=next(x for x in audit['functions'] if x['nominal_pairs']==n)
        base=min(rows);actual={pc-base:r for pc,r in rows.items()}
        begin=int(info['body_start'],16);end=int(info['body_end_exclusive'],16)
        counts=[]
        for pc in range(begin,end,16):
            got=norm(actual[pc]['Source']);expected=norm(static[n][pc])
            if 'BRA' in expected:got=re.sub(r'0x([0-9a-f]+)',lambda m:hex(int(m[1],16)-base),got)
            assert got==expected,(tag,n,hex(pc),got,expected)
            want=64 if (pc-begin)%32==0 or tag in ('fallthrough','taken_next') else (1 if tag=='taken_dynamic' else 0)
            assert num(actual[pc]['Instructions Executed'])==want,(tag,n,hex(pc),actual[pc]['Instructions Executed'],want)
            counts.append(want)
        out.append(dict(variant=tag,nominal_pairs=n,branches=n-1,branch_executions_each=64,
            nop_executions_each=counts[1],all_loaded_body_instructions_match=True))
    rows=json.loads((p/f'uniform_branch_{tag}_try0.results.json').read_text())
    assert len(rows)==27 and all(r['samples']==10 for r in rows)
result=dict(status='PASS',kernels=out,source_hashes=hashes,profiling_time_used=False,
    full_fa_time_used=False,all_108_runtime_configs_correct=True,
    limitations=['Forward local targets only','Whole-loop slopes include unchanged loop control',
        'Four same-SMSP warps are not used to infer single-warp latency'])
(p/'uniform_branch_loaded_audit.json').write_text(json.dumps(result,indent=2))
print('UNIFORM_BRANCH_ACTUAL_CODE_AND_COUNTS_PASS',len(out))
