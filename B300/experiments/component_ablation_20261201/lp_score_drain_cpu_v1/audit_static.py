"""Audit compiled target barriers, unchanged operation counts, and TMEM ranges."""
import hashlib
import json
from pathlib import Path
import re
import sys

H=Path(__file__).resolve().parent;P=H.parent
sys.path.insert(0,str(P))
from prepare_recompiled_corr_policy import parse_sections,encode,opcode
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    arms=('control','skip_steady_drain')
    records={a:json.loads((H/f'smoke_v1/{a}_8193_seed0/worker/run.json').read_text()) for a in arms}
    bodies={a:next(iter(parse_sections((H/f'smoke_v1/{a}_8193_seed0/worker/selected.sass').read_text()).values())) for a in arms}
    counts=[records[a]['opcode_counts'] for a in arms];c,b=counts
    protected=[op for op in set(c)|set(b) if op.startswith(('UTC','UTMA','LDTM','STTM','LDG','LDS','STS','FENCE','SYNCS','MUFU','FADD','FFMA','FMUL','F2FP','FMNMX'))]
    assert all(c.get(op,0)==b.get(op,0) for op in protected)
    assert c['UTCQMMA']==b['UTCQMMA']==48
    assert (c['BAR.SYNC.DEFER_BLOCKING'],b['BAR.SYNC.DEFER_BLOCKING'])==(16,15)
    assert (c['BAR.ARV'],b['BAR.ARV'])==(9,8)
    for r in records.values():
        assert r['status']=='PASS_SCORE_DRAIN_SHAPE_OUTPUT' and r['finite'] and r['repeat_bitwise_equal'] and r['control_bitwise_equal']
        assert not r['opcode_counts'].get('LDL') and not r['opcode_counts'].get('STL')
        assert 'REG:128 STACK:0' in r['resources'] and 'LOCAL:0' in r['resources']
    s={x['pc']:x['asm'] for x in bodies['skip_steady_drain']}
    required={0x40a0:'ISETP.NE.U32.AND P0, PT, RZ, UR28, PT',0x4310:'@!P0 BAR.SYNC.DEFER_BLOCKING 0xc, 0xa0',
        0x53b0:'BAR.SYNC.DEFER_BLOCKING 0xc, 0xa0',0x5ba0:'BAR.SYNC.DEFER_BLOCKING 0xb, 0xa0',
        0x8050:'BAR.ARV 0xb, 0xa0',0x8080:'BAR.ARV 0xc, 0xa0',
        0xa5f0:'BRA.U !UP0, 0xa650',0xa600:'UIADD3 UR9, UPT, UPT, UR4, 0x2, URZ',
        0xa620:'UISETP.NE.U32.AND UP1, UPT, UR13, UR9, UPT',0xa640:'@!P0 BAR.ARV 0xc, 0xa0',
        0xb390:'VOTEU.ANY UR4, UPT, !PT',0xb3b0:'UISETP.NE.U32.AND UP0, UPT, UR4, URZ, UPT',
        0xb920:'VOTEU.ANY UR4, UPT, !PT',0xb940:'UISETP.NE.U32.AND UP1, UPT, UR4, URZ, UPT'}
    for pc,text in required.items():assert s[pc]==text,(hex(pc),s.get(pc))
    assert not any('BAR.ARV 0xb' in x['asm'] for x in bodies[arms[1]] if 0xa500<x['pc']<0xab00)
    core={}
    for op in ('UTCQMMA','UTCCP.T.S.4x32dp128bit','UTMALDG.3D','UTMASTG.4D','STTM.x8'):
        aa,bb=[[x for x in bodies[a] if opcode(x)==op] for a in arms]
        core[op]=dict(count=len(aa),machine_words_identical=encode(aa)==encode(bb),assembly_identical=[x['asm'] for x in aa]==[x['asm'] for x in bb],assembly_differences=[dict(index=i,control=x['asm'],treatment=y['asm']) for i,(x,y) in enumerate(zip(aa,bb)) if x['asm']!=y['asm']])
    assert core['UTCCP.T.S.4x32dp128bit']['assembly_identical']
    for op in ('UTMALDG.3D','UTMASTG.4D'):assert core[op]['machine_words_identical']
    copies=[x['asm'] for x in bodies[arms[1]] if opcode(x)=='UTCCP.T.S.4x32dp128bit']
    bases=sorted({int(re.search(r'tmem\[0x([0-9a-f]+)\]',x)[1],16) for x in copies})
    assert bases==[0x40,0x44,0x60,0x64,0xc0,0xc4,0xe0,0xe4,0x100,0x104,0x180,0x184]
    assert (H/'layout_audit.log').read_text().count('COLS 4 4')==2
    pcols=set(range(32,64))|set(range(160,192))
    assert all(not(pcols & set(range(base,base+4))) for base in bases)
    result=dict(status='PASS_SCORE_DRAIN_STATIC_AUDIT',provenance=records['control']['provenance'],
        compiled_cubin_sha256={a:r['compiled_cubin_sha256'] for a,r in records.items()},
        protected_opcode_counts={op:c.get(op,0) for op in sorted(protected)},
        opcode_differences={op:[c.get(op,0),b.get(op,0)] for op in sorted(set(c)|set(b)) if c.get(op,0)!=b.get(op,0)},
        core=core,scale_copy_base_columns=bases,scale_columns_per_copy=4,verified_sass={hex(k):v for k,v in required.items()},
        first_boundary_and_other_sync_retained=True,source_manifest_sha256=sha(H/'overlay_v1/manifest.json'),layout_log_sha256=sha(H/'layout_audit.log'),
        caveat='MMA and two P-store operands use different assigned registers; UTCCP scheduling control bits also change. Do not claim the binary differs only at barrier words. Source non-target call multiset, static counts, stress outputs and subsequent dynamic counters provide separate checks.')
    (H/'static_review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(status=result['status'],opcode_differences=result['opcode_differences'],scale_base_columns=bases)))
if __name__=='__main__':main()
