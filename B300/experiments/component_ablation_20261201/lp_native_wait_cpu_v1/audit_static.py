"""Check complete FA math and data movement; require manually reviewed wait sites."""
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
    assert c['LDTM.STAT.x32.MAX.F32']==b['LDTM.STAT.x32.MAX.F32']==4
    for r in records.values():
        assert r['status']=='PASS_NATIVE_WAIT_SHAPE_OUTPUT' and r['finite'] and r['repeat_bitwise_equal'] and r['control_bitwise_equal']
        assert r['against_original_bf16_FP32_golden']['pass'] and r['correct_FA_math_preserved']
        assert not r['opcode_counts'].get('LDL') and not r['opcode_counts'].get('STL')
        assert 'REG:128 STACK:0' in r['resources'] and 'LOCAL:0' in r['resources']
    sites=json.loads((H/'reviewed_sass_sites.json').read_text())
    for arm in arms:
        assert sites[arm]['cubin_sha256']==records[arm]['compiled_cubin_sha256']
        bypc={x['pc']:x['asm'] for x in bodies[arm]}
        for pc,asm in sites[arm]['instructions'].items():assert bypc[int(pc,16)]==asm
        order=sites[arm]['order']
        assert order==sorted(order)
        assert sites[arm]['wait_count_in_steady_iteration']==2
        d=sites[arm]
        assert '0x70' in bypc[d['qk0_wait']] and '0x78' in bypc[d['qk1_wait']]
        assert len([x for x in bodies[arm] if d['pv1_first']<=x['pc']<=d['pv1_last'] and opcode(x)=='UTCQMMA'])==4
        if arm=='control':assert d['qk0_commit']<d['qk0_wait']<d['pv1_first']<d['pv1_last']<d['qk1_scale_first']<d['qk1_wait']
        else:
            assert d['qk0_commit']<d['pv1_first']<d['pv1_last']<d['qk0_wait']<d['qk1_scale_first']<d['qk1_wait']
            assert not any('[UR41+0x70]' in x['asm'] for x in bodies[arm] if d['qk0_commit']<x['pc']<d['qk0_wait'])
    core={}
    for op in ('UTCQMMA','UTCCP.T.S.4x32dp128bit','UTMALDG.3D','UTMASTG.4D','STTM.x8','LDTM.STAT.x32.MAX.F32','MUFU.EX2','FADD2','F2FP.F8.F32.PACK_AB'):
        aa,bb=[[x for x in bodies[a] if opcode(x)==op] for a in arms]
        core[op]=dict(count=len(aa),machine_words_identical=encode(aa)==encode(bb),assembly_identical=[x['asm'] for x in aa]==[x['asm'] for x in bb],assembly_differences=[dict(index=i,control=x['asm'],treatment=y['asm']) for i,(x,y) in enumerate(zip(aa,bb)) if x['asm']!=y['asm']])
    result=dict(status='PASS_NATIVE_WAIT_STATIC_AUDIT',provenance=records['control']['provenance'],compiled_cubin_sha256={a:r['compiled_cubin_sha256'] for a,r in records.items()},
      protected_opcode_counts={op:c.get(op,0) for op in sorted(protected)},opcode_differences={op:[c.get(op,0),b.get(op,0)] for op in sorted(set(c)|set(b)) if c.get(op,0)!=b.get(op,0)},
      core=core,reviewed_sites_sha256=sha(H/'reviewed_sass_sites.json'),source_manifest_sha256=sha(H/'overlay_v1/manifest.json'),
      caveat='Source wait placement experiment; register allocation and scheduling can change. Complete FA arithmetic, memory and synchronization opcode counts are separately checked; dynamic counters remain required.')
    (H/'static_review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(status=result['status'],opcode_differences=result['opcode_differences'])))
if __name__=='__main__':main()
