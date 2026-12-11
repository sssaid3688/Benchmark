"""Check emitted wait placement and preserve all protected operation counts."""
import hashlib
import json
from pathlib import Path
import sys
H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P))
from prepare_recompiled_corr_policy import parse_sections,encode,opcode
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    arms=('control','defer_qk0_wait')
    records={a:json.loads((H/f'smoke_v1/{a}_8193_seed0/worker/run.json').read_text()) for a in arms}
    bodies={a:next(iter(parse_sections((H/f'smoke_v1/{a}_8193_seed0/worker/selected.sass').read_text()).values())) for a in arms}
    c,b=[records[a]['opcode_counts'] for a in arms]
    protected=[op for op in set(c)|set(b) if op.startswith(('UTC','UTMA','LDTM','STTM','LDG','LDS','STS','FENCE','SYNCS','BAR','MUFU','FADD','FFMA','FMUL','F2FP','FMNMX'))]
    assert all(c.get(op,0)==b.get(op,0) for op in protected)
    assert c['UTCQMMA']==b['UTCQMMA']==48
    for r in records.values():
        assert r['status']=='PASS_MMA_WAIT_SHAPE_OUTPUT' and r['finite'] and r['repeat_bitwise_equal'] and r['control_bitwise_equal']
        assert not r['opcode_counts'].get('LDL') and not r['opcode_counts'].get('STL')
        assert 'REG:128 STACK:0' in r['resources'] and 'LOCAL:0' in r['resources']
    required={
      'control':{0x4560:'UTCBAR [UR27], URZ',0x45a0:'SYNCS.PHASECHK.TRANS64.TRYWAIT P0, [UR41+0x70], R16',0x45f0:'UTCCP.T.S.4x32dp128bit tmem[0xc0], gdesc[UR38]',0x4940:'UTCBAR [UR14], URZ',0x4950:'BAR.SYNC.DEFER_BLOCKING 0xb, 0xa0',0x4a70:'SYNCS.PHASECHK.TRANS64.TRYWAIT P0, [UR41+0x78], R16'},
      'defer_qk0_wait':{0x45e0:'UTCBAR [UR28], URZ',0x45f0:'SYNCS.PHASECHK.TRANS64.TRYWAIT P0, [UR41+0x88], R2',0x4660:'UTCCP.T.S.4x32dp128bit tmem[0xc0], gdesc[UR44]',0x48b0:'UTCBAR [UR12], URZ',0x48c0:'SYNCS.PHASECHK.TRANS64.TRYWAIT P0, [UR41+0x70], R2',0x48e0:'BAR.SYNC.DEFER_BLOCKING 0xb, 0xa0',0x4940:'UTCCP.T.S.4x32dp128bit tmem[0x60], gdesc[UR58]',0x4ae0:'SYNCS.PHASECHK.TRANS64.TRYWAIT P0, [UR41+0x78], R2'}}
    for arm,checks in required.items():
        bypc={x['pc']:x['asm'] for x in bodies[arm]}
        for pc,text in checks.items():assert bypc[pc]==text,(arm,hex(pc),bypc.get(pc))
    t=bodies[arms[1]]
    assert [x['pc'] for x in t if 0x45e0<x['pc']<0x48c0 and '[UR41+0x70]' in x['asm']]==[]
    assert len([x for x in t if 0x4770<x['pc']<0x48b0 and opcode(x)=='UTCQMMA'])==4
    core={}
    for op in ('UTCQMMA','UTCCP.T.S.4x32dp128bit','UTMALDG.3D','UTMASTG.4D','STTM.x8'):
        aa,bb=[[x for x in bodies[a] if opcode(x)==op] for a in arms]
        core[op]=dict(count=len(aa),machine_words_identical=encode(aa)==encode(bb),assembly_identical=[x['asm'] for x in aa]==[x['asm'] for x in bb],assembly_differences=[dict(index=i,control=x['asm'],treatment=y['asm']) for i,(x,y) in enumerate(zip(aa,bb)) if x['asm']!=y['asm']])
    result=dict(status='PASS_MMA_WAIT_STATIC_AUDIT',provenance=records['control']['provenance'],compiled_cubin_sha256={a:r['compiled_cubin_sha256'] for a,r in records.items()},
      protected_opcode_counts={op:c.get(op,0) for op in sorted(protected)},opcode_differences={op:[c.get(op,0),b.get(op,0)] for op in sorted(set(c)|set(b)) if c.get(op,0)!=b.get(op,0)},
      core=core,verified_sass={a:{hex(k):v for k,v in d.items()} for a,d in required.items()},source_manifest_sha256=sha(H/'overlay_v1/manifest.json'),
      caveat='All waits/notifications and protected opcode counts remain. Compiler reallocates registers: MOV.SPILL/R2UR.FILL rise 2 to 4 each, but no LDL/STL or local stack. This is a source scheduling experiment, not a binary-only relocation.')
    (H/'static_review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(status=result['status'],opcode_differences=result['opcode_differences'])))
if __name__=='__main__':main()
