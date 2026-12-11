"""CPU-only full timed-CFG audit for the paired TMA consumer."""
from collections import Counter
import hashlib,json,re,sys
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P))
from prepare_recompiled_corr_policy import parse_sections,opcode,encode
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
def audit():
    m=json.loads((H/'build_manifest.json').read_text());assert all(sha(H/n)==v for n,v in m['files'].items())
    funcs=parse_sections((H/'sass.txt').read_text());assert len(funcs)==6
    res=(H/'resources.txt').read_text();assert res.count('STACK:0')==res.count('LOCAL:0')==6
    rows=[]
    for name,b in funcs.items():
        by={x['pc']:x for x in b};allcounts=Counter(opcode(x) for x in b)
        assert allcounts['UTCQMMA']==8 and allcounts['UTMALDG.2D']==2 and allcounts['UTCCP.T.S.4x32dp128bit']==4
        assert not allcounts['LDL'] and not allcounts['STL']
        timers=[x['pc'] for x in b if 'SR_CLOCKLO' in x['asm']];assert len(timers)==2;start,end=timers;seen=set();todo=[start]
        while todo:
            pc=todo.pop()
            if pc in seen:continue
            seen.add(pc);x=by[pc]
            if pc==end:continue
            op=opcode(x);asm=x['asm']
            assert not op.startswith(('CALL','RET','EXIT','BPT','LDG','STG','LDS','STS','LDL','STL','UTMA','MUFU')),(name,x)
            if op.startswith('BRA'):
                todo.append(int(re.search(r'0x([0-9a-f]+)$',asm)[1],16))
                if asm.startswith('@') or op=='BRA.U':todo.append(pc+16)
            else:todo.append(pc+16)
        timed=[by[pc] for pc in sorted(seen)];cnt=Counter(opcode(x) for x in timed)
        for op,n in [('UTCQMMA',8),('UTCCP.T.S.4x32dp128bit',4),('UTCBAR',1),('SYNCS.PHASECHK.TRANS64.TRYWAIT',4),('SYNCS.PHASECHK.TRANS64',2),('NANOSLEEP.SYNCS',2)]:assert cnt[op]==n,(name,op,cnt[op])
        rows.append(dict(function=name,function_sha256=hashlib.sha256(encode(b)).hexdigest(),timers=timers,whole_counts=dict(allcounts),
            timed_counts=dict(cnt),timed_instructions=timed,producer_tma=[x for x in b if opcode(x)=='UTMALDG.2D'],
            out_of_line_waits=[x for x in timed if not start<=x['pc']<=end]))
    r=dict(status='PASS_ALL_SIX_CONSUMER_CFGS',build_manifest_sha256=sha(H/'build_manifest.json'),auditor_sha256=sha(__file__),functions=rows,resources=res,
           scope='Consumer clock64 includes all loop branches and both out-of-line full/final-empty waits. Producer TMA is concurrent, outside consumer instruction path; its completion affects full waits. No explicit generic shared/global/local data load/store or SFU in timed consumer, but async SMEM MMA/SF reads remain. LDC/LDCU parameter reads are included.')
    (H/'static_audit.json').write_text(json.dumps(r,indent=2)+'\n');return r
if __name__=='__main__':
    r=audit();print(json.dumps(dict(status=r['status'],functions=len(r['functions']),resources=r['resources'])))
