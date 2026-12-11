"""Audit the precise source change and the compiled steady-loop wait guard."""
import ast
import hashlib
import json
from pathlib import Path
import re

H = Path(__file__).resolve().parent
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def save(p, x): p.write_text(json.dumps(x, indent=2)+'\n')
def instructions(p):
    return {int(m[1],16): m[2].strip() for m in re.finditer(r'/\*([0-9a-f]+)\*/\s+(.*?;)\s*/\*', p.read_text())}

def main():
    arms = ('control', 'skip_interior_wait')
    src = {a: H/f'overlay_v1/{a}/lp_fa4/cute/flash_fwd_sm100.py' for a in arms}
    trees = {a: ast.parse(p.read_text()) for a,p in src.items()}
    changed = []
    methods = {}
    for a,tree in trees.items():
        methods[a] = {n.name: ast.dump(n, include_attributes=False) for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    assert methods[arms[0]].keys() == methods[arms[1]].keys()
    changed = [n for n in methods[arms[0]] if methods[arms[0]][n] != methods[arms[1]][n]]
    assert changed == ['softmax_step']
    records = {a: json.loads((H/f'smoke_v1/{a}_8193_seed0/worker/run.json').read_text()) for a in arms}
    sass = {a: instructions(H/f'smoke_v1/{a}_8193_seed0/worker/selected.sass') for a in arms}
    c,b = (records[a]['opcode_counts'] for a in arms)
    keys = set(c)|set(b)
    protected = [k for k in keys if k.startswith(('UTC','UTMA','STTM','LDTM','SYNCS','BAR.','FENCE','MUFU','FADD','FMUL','F2FP'))]
    assert all(c.get(k,0) == b.get(k,0) for k in protected)
    for r in records.values():
        assert r['opcode_counts']['UTCQMMA'] == 48
        assert r['opcode_counts'].get('LDL',0) == r['opcode_counts'].get('STL',0) == 0
        assert 'REG:128 STACK:0' in r['resources']
    s = sass['skip_interior_wait']
    required = {
        0x7fb0: 'UIADD3 UR13, UPT, UPT, UR15, -0x1, URZ ;',
        0xa4c0: 'SYNCS.PHASECHK.TRANS64.TRYWAIT P0, [UR16], R144 ;',
        0xa520: 'UMOV UR4, URZ ;',
        0xa570: 'SYNCS.PHASECHK.TRANS64.TRYWAIT P2, [UR17], R5 ;',
        0xa8d0: 'UIADD3 UR9, UPT, UPT, UR4, 0x2, URZ ;',
        0xa8e0: 'UISETP.NE.U32.AND UP1, UPT, UR15, UR9, UPT ;',
        0xa8f0: 'BRA.U UP1, 0xa940 ;',
        0xa920: 'SYNCS.PHASECHK.TRANS64.TRYWAIT P0, [UR16], R5 ;',
        0xa940: 'UIADD3 UR4, UPT, UPT, UR4, 0x1, URZ ;',
        0xa950: 'ULOP3.LUT UR8, UR8, 0x1, URZ, 0x3c, !UPT ;',
        0xa970: 'ULOP3.LUT UR5, UR5, 0x1, URZ, 0x3c, !UPT ;',
        0xa980: 'BRA.U UP1, 0xa530 ;',
        0xabd0: 'SYNCS.PHASECHK.TRANS64.TRYWAIT P0, [UR16], R5 ;',
        0xb420: 'VOTEU.ANY UR4, UPT, !PT ;',
        0xb440: 'UISETP.NE.U32.AND UP0, UPT, UR4, URZ, UPT ;',
        0xb460: 'BRA.U !UP0, 0xb9a0 ;',
        0xb9b0: 'VOTEU.ANY UR4, UPT, !PT ;',
        0xb9d0: 'UISETP.NE.U32.AND UP1, UPT, UR4, URZ, UPT ;',
    }
    for addr,inst in required.items(): assert s[addr] == inst, (hex(addr),s.get(addr))
    # Both O correction guards remain constant-false votes and skip their body.
    assert any('BRA.U !UP1' in s[x] for x in s if 0xb9d0 < x < 0xba40)
    result = dict(status='PASS_SOURCE_AND_STATIC_WAIT_GUARD_AUDIT',
        source_sha256={a:sha(p) for a,p in src.items()}, changed_methods=changed,
        complete_cubin_sha256={a:r['compiled_cubin_sha256'] for a,r in records.items()},
        protected_opcode_counts={k:c.get(k,0) for k in sorted(protected)},
        opcode_differences={k:[c.get(k,0),b.get(k,0)] for k in sorted(keys) if c.get(k,0)!=b.get(k,0)},
        verified_sass={hex(k):v for k,v in required.items()},
        interpretation=[
            'UR15 is the ceil-divided KV block count N; UR13=N-1; steady iteration UR4 starts at zero.',
            'At a8f0 the stats-empty wait is bypassed unless UR4+2=N, i.e. the last steady iteration.',
            'First wait a4c0, per-iteration Sready a570, phase flips a950/a970, tail wait abd0 remain.',
            'Two VOTEU.ANY !PT -> compare zero != zero -> skip branches keep both O bodies dynamically skipped.',
            'Source recompilation changes register allocation, scheduling and eight net static instructions; this is a dependency ablation, not the isolated latency of one instruction.',
            'Static operation counts alone are not dynamic-work proof; formal counter batches must separately verify MMA and TMEM traffic.'
        ])
    save(H/'static_review.json',result)
    print(json.dumps(dict(status=result['status'],changed_methods=changed,opcode_differences=result['opcode_differences'])))

if __name__=='__main__': main()
