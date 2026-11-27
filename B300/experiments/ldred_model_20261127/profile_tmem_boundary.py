"""Verify loaded clock locations, load counts and completion-vs-early control."""
import csv,hashlib,json,re,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
prefix=OUT/f'ncu_tmem_boundary_try{next_attempt(OUT/"ncu_tmem_boundary")}'
cmd=[NCU,'--clock-control','none','--cache-control','none','--target-processes','all',
     '--kernel-name-base','mangled','--kernel-id','::regex:^_Z13tmem_boundary:1',
     '--launch-count','6','--section','SourceCounters','--export',str(prefix),
     str(BIN/'b300_fa_tmem_boundary'),str(OUT/'tmem_boundary_wait.cubin')]
if not monitored_run(cmd,prefix,timeout=240):raise RuntimeError('Profile interrupted; inspect before retry')
source=prefix.with_suffix('.source.csv')
with source.open('w') as f:
    subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','source','--print-source','sass','--csv'],stdout=f,check=True)
loaded={};current=None;header=None
for row in csv.reader(source.open()):
    if row and row[0]=='Kernel Name':
        m=re.search(r'tmem_boundary<\(int\)([0-5])>',row[1]);assert m,row[1]
        current=int(m[1]);loaded.setdefault(current,{})
    elif row and row[0]=='Address':header=row
    elif current is not None and row and row[0].startswith('0x') and 'Instructions Executed' in header:
        address=int(row[0],16);asm=row[1].strip().rstrip(';');count=int(row[header.index('Instructions Executed')].replace(',',''))
        if address in loaded[current]:assert loaded[current][address]==(asm,count)
        loaded[current][address]=(asm,count)
assert len(loaded)==6
def normalize(s):
    s=re.sub(r'\b(tmem|gdesc|idesc),\s*\[',r'\1[',s)
    return ' '.join(s.replace('.reuse','').split())
audit=json.loads((OUT/'tmem_boundary_patch_audit.json').read_text())
patches={r['mode']:r for r in audit['changed_functions']};checks=[]
for part in (OUT/'tmem_boundary_wait.sass').read_text().split('Function : ')[1:]:
    name=part.splitlines()[0].strip();mode=int(re.search(r'ILi(\d)EE',name)[1]);patch=patches[mode]
    ins=[(int(m[1],16),m[2].strip()) for m in re.finditer(r'/\*([0-9a-f]+)\*/\s+([^;]+);',part)]
    base=min(loaded[mode]);actual={a-base:v for a,v in loaded[mode].items()}
    for pc,asm in ins:
        if int(patch['old_start_pc'],16)<=pc<=int(patch['end_clock_pc'],16):
            assert normalize(actual[pc][0])==normalize(asm),(mode,hex(pc),actual.get(pc),asm)
    targets=[(pc,asm,count) for pc,(asm,count) in actual.items() if asm.startswith('LDTM')]
    assert len(targets)==(2 if mode>=4 else 1) and all(count==128 for _,_,count in targets),targets
    checks.append(dict(mode=mode,loaded_rotated_clock_region_matches=True,actual_loads=targets,expected_each=128,pass_check=True))
result=dict(checks=checks,source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            cubin_sha256=hashlib.sha256((OUT/'tmem_boundary_wait.cubin').read_bytes()).hexdigest(),
            actual_native_clock_rotation_verified=True,profile_timing_used=False,
            control_bits_note='NCU source display lacks raw control bits; native code selection confirmed by rotated clocks, and early/wait cubins differ only in audited wait-mask bytes. Runtime timing difference supplies an independent ordering control.')
assert result['cubin_sha256']==audit['wait_cubin_sha256']
(OUT/'tmem_boundary_loaded_audit.json').write_text(json.dumps(result,indent=2))
print('TMEM_BOUNDARY_LOADED_CODE_PASS',flush=True)
