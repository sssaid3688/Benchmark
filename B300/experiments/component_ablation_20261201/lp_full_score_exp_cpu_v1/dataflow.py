"""Read-only dataflow check of the real full-exp replacement function."""
import json,re,sys
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P))
from prepare import sha,save
from prepare_recompiled_corr_policy import parse_sections,opcode,encode
from prepare_lp_correction_patch import canonical
from prepare_lp_softmax_components import general_effects
old=H/'smoke_control_native_8193_v1/worker';new=H/'smoke_score_fmax_native_8193_v1/worker'
assert sha(old/'compiled.cubin')=='1fa1d5c2e94186237a40fe87f438dc0cc5d409871be87ed132bc046ec3ef4145'
assert sha(new/'compiled.cubin')=='c774058d9e28b1e7d2b4298b55deb39bd8c22742b53e7fe137d0bebc6902409d'
b0=next(iter(parse_sections((old/'compiled.sass').read_text()).values()));b1=next(iter(parse_sections((new/'compiled.sass').read_text()).values()))
assert len(b0)==len(b1)==4048
changed=[a['pc'] for a,b in zip(b0,b1) if (a['lo'],a['hi'])!=(b['lo'],b['hi'])]
allowed=lambda pc:0x7dd0<=pc<=0xbf70 or 0xf7c0<=pc<=0xf9f0
assert all(allowed(pc) for pc in changed)
# The entire MMA/TMA/correction role text is byte-identical, not just counted.
regions=[]
for begin,end in ((0x7dd0,0xa4a0),(0xa4e0,0xbc90)):
    xs=[x for x in b1 if begin<=x['pc']<=end]
    target=[x for x in xs if re.fullmatch(r'FMNMX R(\d+), R\1, 1, !PT',canonical(x['asm']))]
    assert len(target)==128
    initialized=[]
    for x in target:
        reg=int(re.search(r'FMNMX R(\d+)',x['asm'])[1]);defs=[p for p in xs if p['pc']<x['pc'] and reg in general_effects(p)[1]]
        assert defs and opcode(defs[-1])=='FFMA2',(x,defs[-1] if defs else None)
        initialized.append(dict(target=x,scaled_score_definition=defs[-1]))
    regions.append(dict(begin=begin,end=end,score_operations=initialized))
steady=[x for x in b1 if 0xa4e0<=x['pc']<=0xbc90];targets={x['target']['pc'] for x in regions[1]['score_operations']}
taint=set();passes=[]
for iteration in range(3):
    consumers=[];side_waits=[]
    for x in steady:
        read,written=general_effects(x);op=opcode(x)
        if x['pc'] in targets:taint|=written
        else:
            changed_reads=read&taint
            if changed_reads:
                assert op in ('FADD2','FADD','FMUL','F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C','STTM.x8'),(hex(x['pc']),x['asm'],taint)
                consumers.append(dict(pc=x['pc'],asm=x['asm'],tainted_reads=sorted(changed_reads)))
            taint-=written
            if changed_reads:taint|=written
        if x['pc'] in (0xa510,0xbc60):
            a,b=(0xf8e0,0xf930) if x['pc']==0xa510 else (0xf940,0xf990)
            touched=[];side_live=set(taint)
            for y in b1:
                if a<=y['pc']<=b:
                    rr,ww=general_effects(y);assert not rr&side_live;side_live-=ww;touched.append(y['pc'])
            side_waits.append(dict(branch_pc=x['pc'],audited_pcs=touched))
    passes.append(dict(iteration=iteration,changed_consumers=consumers,taint_at_backedge=sorted(taint),side_waits=side_waits))
assert passes[-1]['taint_at_backedge']==passes[-2]['taint_at_backedge']
tail=[]
for x in b1:
    if 0xbca0<=x['pc']<=0xbf70:
        read,written=general_effects(x)
        if read&taint:tail.append(x)
        taint-=written
assert len(tail)==1 and canonical(tail[0]['asm']).startswith('STS [R2+0x13c], R')
out=dict(status='PASS_FULL_SCORE_EXP_DATAFLOW',old_cubin_sha256=sha(old/'compiled.cubin'),new_cubin_sha256=sha(new/'compiled.cubin'),
    changed_instruction_count=len(changed),all_changes_within_softmax_role_and_its_wait_helpers=True,other_roles_byte_identical=True,
    regions=regions,steady_taint=passes,only_tail_consumer=tail,
    caveat='Source recompilation changes scheduling/register assignments inside the softmax role. This is exp replaced by input-dependent max(x,1), not a zero-cost exact-schedule deletion or correct attention.')
save(H/'dataflow.json',out);print(json.dumps(dict(status=out['status'],changed_instruction_count=len(changed),other_roles_byte_identical=True,tail=tail),indent=2))
