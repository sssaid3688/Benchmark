"""Audit full exp deletion, relocation and downstream dataflow in real SASS."""
import json,re,sys
from collections import Counter
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P))
from prepare import sha,save
from prepare_recompiled_corr_policy import parse_sections,opcode
from prepare_lp_correction_patch import canonical,controls
from prepare_lp_softmax_components import general_effects
old=H/'smoke_control_native_8193_v1/worker';new=H/'smoke_score_mov_native_8193_v1/worker'
assert sha(old/'compiled.cubin')=='1fa1d5c2e94186237a40fe87f438dc0cc5d409871be87ed132bc046ec3ef4145'
assert sha(new/'compiled.cubin')=='c993d3061755418829ed800d5bd2f4397de2f5aebca7cd81793de45f9354fe45'
a,b=[next(iter(parse_sections((p/'compiled.sass').read_text()).values())) for p in (old,new)]
assert (len(a),len(b))==(4048,3792);by_pc={x['pc']:x for x in b}
ca,cb=[Counter(opcode(x) for x in xs) for xs in (a,b)]
assert {k:cb[k]-ca[k] for k in ca.keys()|cb.keys() if ca[k]!=cb[k]}=={'MUFU.EX2':-256}
relocations=[];unchanged=0
for x in a:
    pc=x['pc']
    if 0x7dd0<=pc<=0xbf70 or 0xf7c0<=pc<=0xf9f0:continue
    newpc=pc if pc<0x7dd0 else pc-0x1000;y=by_pc[newpc];asm=canonical(x['asm']);op=opcode(x)
    if op.startswith(('BRA','CALL.')):
        target=int(re.search(r'0x([0-9a-f]+)',asm)[1],16)
        asm=re.sub(r'0x[0-9a-f]+',hex(target if target<0x7dd0 else target-0x1000),asm)
    assert asm==canonical(y['asm']),(x,y)
    assert controls(x)==controls(y),(x,y)
    if (x['lo'],x['hi'])!=(y['lo'],y['hi']):
        assert op.startswith(('BRA','CALL.','RET.')),(x,y)
        relocations.append(dict(old=x,new=y))
    else:unchanged+=1
regions=[]
for lo,hi in ((0x7dd0,0x9ca0),(0x9ce0,0xac90)):
    xs=[x for x in b if lo<=x['pc']<=hi];targets=[x for x in xs if opcode(x)=='FFMA2']
    assert len(targets)==64
    outputs=set().union(*(general_effects(x)[1] for x in targets));assert len(outputs)==128
    assert sum(opcode(x)=='F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C' for x in xs)==64
    regions.append(dict(begin=lo,end=hi,score_scaling_targets=targets,scaled_registers=sorted(outputs)))
steady=[x for x in b if 0x9ce0<=x['pc']<=0xac90];targets={x['pc'] for x in regions[1]['score_scaling_targets']}
taint=set();passes=[]
for iteration in range(3):
    consumers=[];waits=[]
    for x in steady:
        rr,ww=general_effects(x);op=opcode(x)
        if x['pc'] in targets:taint|=ww
        else:
            touched=rr&taint
            if touched:
                assert op in ('FADD2','FADD','FMUL','F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C','STTM.x8'),(x,sorted(touched))
                consumers.append(dict(pc=x['pc'],asm=x['asm'],tainted_reads=sorted(touched)))
            taint-=ww
            if touched:taint|=ww
        if x['pc'] in (0x9d10,0xac60):
            lo,hi=(0xe8e0,0xe930) if x['pc']==0x9d10 else (0xe940,0xe990);live=set(taint);touched=[]
            for y in b:
                if lo<=y['pc']<=hi:
                    read,write=general_effects(y);assert not read&live,(y,sorted(read&live));live-=write;touched.append(y['pc'])
            waits.append(dict(branch_pc=x['pc'],audited_pcs=touched))
    assert sum(canonical(c['asm']).startswith('F2FP.SATFINITE.E4M3') for c in consumers)==64
    passes.append(dict(iteration=iteration,changed_consumers=consumers,taint_at_backedge=sorted(taint),side_waits=waits))
assert passes[-1]['taint_at_backedge']==passes[-2]['taint_at_backedge']
tail=[]
for x in b:
    if 0xaca0<=x['pc']<=0xaf70:
        rr,ww=general_effects(x)
        if rr&taint:tail.append(x)
        taint-=ww
assert len(tail)==1 and canonical(tail[0]['asm']).startswith('STS [R2+0x13c], R')
out=dict(status='PASS_FULL_SCORE_EXP_DATAFLOW',old_cubin_sha256=sha(old/'compiled.cubin'),new_cubin_sha256=sha(new/'compiled.cubin'),
    non_softmax_semantic_sequences_match=True,non_softmax_schedule_controls_match=True,other_roles_byte_identical=False,
    unchanged_other_role_instructions=unchanged,relocated_control_flow=relocations,regions=regions,steady_taint=passes,only_tail_consumer=tail,
    caveat='Exactly 256 EX2 instructions removed, no other opcode count delta. Compiler reschedules and reallocates softmax registers; other roles retain semantic sequences and controls with only relative branch/call/return relocation. This is a diagnostic, not correct attention.')
save(H/'dataflow.json',out);print(json.dumps(dict(status=out['status'],unchanged_other_role_instructions=unchanged,relocations=len(relocations),tail=tail),indent=2))
