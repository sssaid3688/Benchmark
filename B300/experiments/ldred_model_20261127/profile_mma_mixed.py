"""Verify loaded MMA counts for grouping=1 and grouping=64, without using profile times."""
import csv,hashlib,json,re,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
results=[]
for grouping,invocation in [(1,1),(64,241)]:
    stem=f'ncu_mma_mixed_g{grouping}'
    prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
    cmd=[NCU,'--clock-control','none','--cache-control','none','--target-processes','all',
         '--kernel-name-base','mangled','--kernel-id',f'::regex:^_Z9mma_mixed:{invocation}',
         '--launch-count','1','--section','SourceCounters','--export',str(prefix),str(BIN/'b300_fa_mma_mixed')]
    if not monitored_run(cmd,prefix,timeout=180):raise RuntimeError('Audit interrupted; inspect before retry')
    source=prefix.with_suffix('.source.csv')
    with source.open('w') as f:
        subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','source','--print-source','sass','--csv'],stdout=f,check=True)
    loaded={};header=None;names=set()
    for row in csv.reader(source.open()):
        if row and row[0]=='Kernel Name':names.add(row[1])
        elif row and row[0]=='Address':header=row
        elif row and row[0].startswith('0x') and header and 'Instructions Executed' in header:
            address=int(row[0],16);asm=row[1].strip();count=int(row[header.index('Instructions Executed')].replace(',',''))
            if address in loaded:assert loaded[address]==(asm,count)
            loaded[address]=(asm,count)
    assert len(names)==1,names
    mmas=[(address,asm,count) for address,(asm,count) in loaded.items() if asm.startswith('UTCQMMA')]
    assert len(mmas)==8 and all(count==8*64 for _,_,count in mmas),mmas
    ss=[r for r in mmas if re.match(r'UTCQMMA\.2CTA\s+gdesc',r[1])]
    ts=[r for r in mmas if re.match(r'UTCQMMA\.2CTA\s+tmem',r[1])]
    assert len(ss)==len(ts)==4,(ss,ts)
    results.append(dict(grouping=grouping,invocation=invocation,rounds=8,tiles=64,
                        ss_instructions=sum(x[2] for x in ss),ts_instructions=sum(x[2] for x in ts),
                        expected_each=8*64*4,pass_check=True,loaded_mmas=mmas,
                        source_sha256=hashlib.sha256(source.read_bytes()).hexdigest()))
audit=dict(results=results,performance_from_profile_used=False,
           executable_sha256=hashlib.sha256((BIN/'b300_fa_mma_mixed').read_bytes()).hexdigest())
assert audit['executable_sha256']==json.loads((OUT/'mma_mixed_audit.json').read_text())['sha256']
(OUT/'mma_mixed_loaded_audit.json').write_text(json.dumps(audit,indent=2))
print('MMA_MIXED_DYNAMIC_COUNTS_PASS',flush=True)
