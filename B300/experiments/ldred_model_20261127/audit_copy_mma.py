from pathlib import Path
import csv,hashlib,json,re
p=Path(__file__).resolve().parent
patch=json.loads((p/'copy_mma_patch_audit.json').read_text())
assert hashlib.sha256((p/'copy_mma_boundary').read_bytes()).hexdigest()==patch['patched_sha256']
static={}
for part in (p/'copy_mma_boundary.sass').read_text().split('Function : ')[1:]:
    name=part.splitlines()[0].strip();m=re.search(r'ILi128ELb([01])ELi([1248])EE',name);assert m
    key=(int(m[1]),int(m[2]))
    static[key]=dict(name=name,ins={int(m[1],16):m[2].strip() for m in re.finditer(r'/\*([0-9a-f]+)\*/\s+([^;]+);',part)})
def number(x):return int(x.replace(',',''))
def norm(x):return ' '.join(re.sub(r'\b(tmem|gdesc|idesc),\s*\[',r'\1[',x).replace('.reuse','').rstrip(';').split())
out=[];hashes={}
for mode in (0,1,2):
    source=p/f'ncu_copy_mma_mode{mode}_try0.source.csv';hashes[source.name]=hashlib.sha256(source.read_bytes()).hexdigest()
    loaded={};key=None;header=None
    for row in csv.reader(source.open()):
        if row and row[0]=='Kernel Name':
            m=re.search(r'copy_mma_probe<\(int\)128, \(bool\)([01]), \(int\)([1248])>',row[1]);assert m,row
            key=(int(m[1]),int(m[2]));loaded.setdefault(key,{})
        elif row and row[0]=='Address':header=row
        elif row and row[0].startswith('0x') and header:
            loaded[key][int(row[0],16)]=dict(zip(header,row))
    assert len(loaded)==(2 if mode<2 else 8)
    for key,rows in sorted(loaded.items()):
        base=min(rows);actual={pc-base:r for pc,r in rows.items()};ins=static[key]['ins']
        c=next(c for c in patch['changed_functions'] if c['function']==static[key]['name'])
        first_mma=min(pc for pc,a in ins.items() if 'UTCQMMA' in a)
        for pc,a in ins.items():
            if int(c['old_clock_pc'],16)<=pc<=first_mma:
                assert norm(a)==norm(actual[pc]['Source']),(mode,key,hex(pc),a,actual.get(pc))
        copies=[r for r in actual.values() if 'UTCCP.T.S.' in r['Source']]
        mmas=[r for r in actual.values() if 'UTCQMMA.' in r['Source']]
        assert len(copies)==1 and len(mmas)==key[1]
        assert all(number(r['Instructions Executed'])==128 for r in mmas)
        # One elected issuer lane. Uniform-false copy must have zero active lanes.
        cp_threads=number(copies[0]['Predicated-On Thread Instructions Executed'])
        assert cp_threads==(0 if mode==0 else 128),(mode,key,cp_threads)
        out.append(dict(cp_mode=mode,ts=key[0],commands=key[1],loaded_rotated_region_matches=True,
            mma_warp_executions_each=128,copy_predicated_threads=cp_threads,
            copy_warp_executions=number(copies[0]['Instructions Executed'])))
result=dict(status='PASS',kernels=out,source_hashes=hashes,patched_sha256=patch['patched_sha256'],
    profiling_time_used=False,full_fa_time_used=False)
(p/'copy_mma_loaded_audit.json').write_text(json.dumps(result,indent=2))
print('COPY_MMA_ACTUAL_CODE_AND_COUNTS_PASS',len(out))
