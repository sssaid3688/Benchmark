import csv,hashlib,json,re,sys
from run_ablation import OUT
from pathlib import Path
source=Path(sys.argv[1]) if len(sys.argv)>1 else OUT/'ncu_tmem_stream_try0.source.csv'
loaded={};current=None;header=None
for row in csv.reader(source.open()):
    if row and row[0]=='Kernel Name':
        current=int(re.search(r'tmem_stream<\(int\)(\d)>',row[1])[1]);loaded.setdefault(current,{})
    elif row and row[0]=='Address':header=row
    elif current is not None and row and row[0].startswith('0x') and 'Instructions Executed' in header:
        loaded[current][int(row[0],16)]=(row[1].strip().rstrip(';'),int(row[header.index('Instructions Executed')].replace(',','')))
assert len(loaded)==3
def norm(s):
    return ' '.join(re.sub(r'\b(tmem|gdesc|idesc),\s*\[',r'\1[',s).replace('.reuse','').split())
checks=[]
for part in (OUT/'tmem_stream_probe.sass').read_text().split('Function : ')[1:]:
    mode=int(re.search(r'ILi(\d)EE',part.splitlines()[0])[1])
    ins=[(int(m[1],16),m[2].strip()) for m in re.finditer(r'/\*([0-9a-f]+)\*/\s+([^;]+);',part)]
    clocks=[pc for pc,s in ins if 'SR_CLOCKLO' in s];assert len(clocks)==2
    base=min(loaded[mode]);actual={a-base:v for a,v in loaded[mode].items()}
    for pc,asm in ins:
        if clocks[0]<=pc<=clocks[1]:
            observed=actual[pc][0]
            if 'BRA' in observed:
                observed=re.sub(r'0x([0-9a-f]+)',lambda m:hex(int(m[1],16)-base),observed)
            assert norm(observed)==norm(asm),(mode,hex(pc),actual.get(pc),asm)
    loads=[(hex(pc),asm,count) for pc,(asm,count) in actual.items() if asm.startswith('LDTM')]
    adds=[(hex(pc),asm,count) for pc,(asm,count) in actual.items() if clocks[0]<pc<clocks[1] and asm.startswith('FADD')]
    assert len(loads)==(1 if mode==2 else 2) and all(c==8*1024 for _,_,c in loads),loads
    assert len(adds)==2 and all(c==8*1024 for _,_,c in adds),adds
    checks.append(dict(mode=mode,loaded_timed_region_matches=True,loads=loads,checksum_adds=adds,pass_check=True))
result=dict(checks=checks,source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
    cubin_sha256=hashlib.sha256((OUT/'tmem_stream_probe.cubin').read_bytes()).hexdigest(),
    native_stride=64,warps=8,iterations=1024,profile_timing_used=False)
(OUT/'tmem_stream_loaded_audit.json').write_text(json.dumps(result,indent=2))
print('TMEM_STREAM_LOADED_CODE_AND_DYNAMIC_COUNTS_PASS',flush=True)
