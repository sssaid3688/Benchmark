"""Supplementary read-only control-flow audit of every timed reachable path."""
from collections import Counter
import hashlib,json,re,sys
from pathlib import Path
P=Path(__file__).resolve().parent;sys.path.insert(0,str(P))
from prepare_recompiled_corr_policy import parse_sections,opcode,encode
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def review(h):
    m=json.loads((h/'build_manifest.json').read_text());assert all(sha(h/n)==v for n,v in m['files'].items())
    result=[]
    for name,body in parse_sections((h/'sass.txt').read_text()).items():
        bypc={x['pc']:x for x in body};timers=[x['pc'] for x in body if 'SR_CLOCKLO' in x['asm']];assert len(timers)==2
        start,end=timers;todo=[start];seen=set()
        while todo:
            pc=todo.pop()
            if pc in seen:continue
            seen.add(pc);x=bypc[pc]
            if pc==end:continue
            asm=x['asm'];op=opcode(x)
            assert not op.startswith(('CALL','RET','EXIT','BPT','LDG','STG','LDS','STS','LDL','STL','UTMA','MUFU')),(name,pc,asm)
            if op.startswith('BRA'):
                dest=int(re.search(r'0x([0-9a-f]+)$',asm)[1],16);todo.append(dest)
                if asm.startswith('@') or op=='BRA.U':todo.append(pc+16)
            else:todo.append(pc+16)
        timed=[bypc[pc] for pc in sorted(seen)];counts=Counter(opcode(x) for x in timed)
        assert counts['UTCQMMA']==4 and counts['UTCBAR']==1 and counts['NANOSLEEP.SYNCS']==1
        assert counts['SYNCS.PHASECHK.TRANS64.TRYWAIT']==2 and counts['SYNCS.PHASECHK.TRANS64']==1
        assert counts['UTCCP.T.S.4x32dp128bit']==(0 if h.name=='lp_1cta_supply_cpu_v1' else 2)
        outside=[x for x in timed if not start<=x['pc']<=end];assert len(outside)==5
        result.append(dict(function=name,function_sha256=hashlib.sha256(encode(body)).hexdigest(),timer_pcs=timers,
                           counts=dict(counts),out_of_line_wait=outside,all_reachable_instructions=timed))
    out=dict(status='PASS_ALL_TIMED_CONTROL_FLOW_PATHS',reviewer_sha256=sha(Path(__file__)),build_manifest_sha256=sha(h/'build_manifest.json'),functions=result,
             note='Includes the compiler out-of-line trywait/nanosleep loop; original pre-run static audits are retained unchanged.')
    (h/'control_flow_review.json').write_text(json.dumps(out,indent=2)+'\n')
    return dict(directory=h.name,status=out['status'])

if __name__=='__main__':print(json.dumps([review(P/x) for x in sys.argv[1:]],indent=2))
