"""CPU-only verification of the timed SASS interval and build identities."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P))
from prepare_recompiled_corr_policy import parse_sections,encode,opcode
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def audit():
    m=json.loads((H/'build_manifest.json').read_text())
    assert all(sha(H/name)==digest for name,digest in m['files'].items())
    funcs=parse_sections((H/'sass.txt').read_text());assert len(funcs)==2
    resources=(H/'resources.txt').read_text();assert resources.count('STACK:0')==2 and resources.count('LOCAL:0')==2
    result=[]
    for name,body in funcs.items():
        counts=Counter(opcode(x) for x in body);assert counts['UTCQMMA']==4 and not counts['LDL'] and not counts['STL']
        timers=[i for i,x in enumerate(body) if 'SR_CLOCKLO' in x['asm']];assert len(timers)==2
        timed=body[timers[0]:timers[1]+1];ops=Counter(opcode(x) for x in timed)
        assert ops['UTCQMMA']==4 and ops['UTCBAR']==1 and ops['UTCCP.T.S.4x32dp128bit']==2
        assert all('4x32dp128bit' in x['asm'] for x in timed if opcode(x).startswith('UTCCP'))
        assert not any(op.startswith(('LDG','STG','LDS','STS','UTMA','MUFU')) for op in ops)
        assert any(op.startswith('SYNCS.PHASECHK') for op in ops)
        assert any(op.startswith('BRA') for op in ops)
        result.append(dict(function=name,function_sha256=hashlib.sha256(encode(body)).hexdigest(),counts=dict(counts),
                           clock_pcs=[hex(body[i]['pc']) for i in timers],timed_opcode_counts=dict(ops),timed_instructions=timed,
                           utcqmma=[x for x in body if opcode(x)=='UTCQMMA']))
    out=dict(status='PASS_BUILD_AND_TIMED_SASS_STRUCTURE',build_manifest_sha256=sha(H/'build_manifest.json'),
             audit_sha256=sha(Path(__file__)),functions=result,resources=resources,layout=(H/'layout.txt').read_text())
    (H/'static_audit.json').write_text(json.dumps(out,indent=2)+'\n');return out

if __name__=='__main__':
    x=audit();print(json.dumps(dict(status=x['status'],layout=x['layout'],resources=x['resources'],functions=[dict(name=f['function'],clocks=f['clock_pcs'],timed=f['timed_opcode_counts']) for f in x['functions']]),indent=2))
