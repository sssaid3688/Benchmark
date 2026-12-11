"""CPU-only fixed-schedule LP partial-exp and P-pack component patches."""
import argparse
from collections import Counter
from pathlib import Path
import re
import subprocess

from audit_lp_rowsum_cpu import effects,regs
from prepare_recompiled_corr_policy import parse_sections,encode,sha,write_json,controls,opcode
from prepare_lp_correction_patch import canonical
from run_lp_guard_policy import artifacts

P=Path(__file__).resolve().parent
CTRL_MASK=((1<<17)-1)<<41
FUNCTION_SHA='53669f419badbb2cda14d2b69a4c503b7a531083a3596abd4a33af624b5b44d2'
COMPONENTS=('keep','exp68','packzero32')

def general_effects(x):
    asm=canonical(x['asm']);op=opcode(x)
    if op.startswith('LDTM.x'):
        m=re.fullmatch(r'LDTM.x(\d+) R(\d+), (.*)',asm);assert m
        return regs(m[3]),set(range(int(m[2]),int(m[2])+int(m[1])))
    try:return effects(x)
    except AssertionError:pass
    m=re.match(r'(?:@\S+ )?\S+ (R\d+), (.*)',asm)
    written=regs(m[1]) if m and not asm.startswith('@') else set()
    read=regs(m[2]) if m else regs(asm)
    return read,written

def audit(xs):
    assert sha(encode(xs))==FUNCTION_SHA
    region=[x for x in xs if 0xa4e0<=x['pc']<=0xbc90]
    exp=[x for x in region if opcode(x)=='MUFU.EX2' and x['pc']!=0xa6d0]
    assert len(exp)==128
    assert canonical(xs[0xa6d0//16]['asm'])=='MUFU.EX2 R149, R149'
    selected=[x for x in exp if controls(x)['wrbar']==controls(x)['rdbar']==7]
    assert len(selected)==68
    initialized=[]
    for x in selected:
        m=re.fullmatch(r'MUFU.EX2 R(\d+), R(\d+)',canonical(x['asm']))
        assert m and m[1]==m[2]
        r=int(m[1]);defs=[p for p in region if p['pc']<x['pc'] and r in effects(p)[1]]
        last=defs[-1]
        assert opcode(last)=='FFMA2'
        initialized.append(dict(pc=x['pc'],register=r,preceding_definition=last))
    conversions=[x for x in region if opcode(x).startswith('F2FP.')]
    assert len(conversions)==64 and all(controls(x)['wrbar']==controls(x)['rdbar']==7 for x in conversions)
    stores=[x for x in region if opcode(x)=='STTM.x8']
    assert len(stores)==4 and all(x['asm'].endswith(', R4') for x in stores)
    mov_targets=set();consumed=set();groups=[];lower=0xa4e0
    for store in stores:
        group=[x for x in conversions if lower<x['pc']<store['pc']]
        # Conversion of a future group may be interleaved before this store.
        assert len(group)>8
        selected_last=[]
        for reg in range(4,12):
            candidates=[x for x in group if effects(x)[1]=={reg}]
            assert candidates
            last=candidates[-1];selected_last.append(last['pc']);mov_targets.add(last['pc'])
            # Nothing else may rewrite the packed word before this store.
            assert not any(reg in effects(x)[1] for x in region if last['pc']<x['pc']<store['pc'])
        consumed.update(x['pc'] for x in group)
        groups.append(dict(store=store,convert_pcs=[x['pc'] for x in group],zero_mov_pcs=selected_last))
        lower=store['pc']
    assert len(mov_targets)==32 and consumed=={x['pc'] for x in conversions}
    changes={'exp68':{x['pc']:'NOP' for x in selected},
             'packzero32':{x['pc']:('MOV_ZERO' if x['pc'] in mov_targets else 'NOP') for x in conversions}}
    propagation={}
    for mode,targets in changes.items():
        taint=set();passes=[]
        for iteration in range(3):
            accepted=[];branch_states=[]
            for x in region:
                read,written=effects(x);pc=x['pc'];op=opcode(x)
                if pc in targets:
                    taint|=written
                else:
                    changed=read&taint
                    if changed:
                        if mode=='packzero32':
                            assert op=='STTM.x8',dict(mode=mode,pc=hex(pc),asm=x['asm'],changed=sorted(changed))
                        else:
                            assert op in ['FADD2','FADD','FMUL','F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C','STTM.x8'],dict(pc=hex(pc),asm=x['asm'])
                            if op in ['FADD','FMUL']:assert pc in [0xbc50,0xba80]
                        accepted.append(dict(pc=pc,asm=x['asm'],changed_reads=sorted(changed)))
                    taint-=written
                    if changed:taint|=written
                if pc in [0xa510,0xbc60]:
                    # Out-of-line paths only spin on these phase registers.
                    side=(0xf8e0,0xf930) if pc==0xa510 else (0xf940,0xf990)
                    side_live=set(taint);side_reads=[]
                    for y in xs:
                        if not side[0]<=y['pc']<=side[1]:continue
                        yr,yw=general_effects(y)
                        assert not side_live&yr,dict(mode=mode,pc=hex(y['pc']),asm=y['asm'])
                        side_live-=yw;side_reads.extend(yr)
                    branch_states.append(dict(pc=pc,tainted_regs=sorted(taint),wait_reference_regs=sorted(set(side_reads))))
            passes.append(dict(iteration=iteration,accepted_changed_consumers=accepted,
                               tainted_at_backedge=sorted(taint),side_waits=branch_states))
        # At role exit only normalization sum may carry changed data.
        tail=[x for x in xs if 0xbca0<=x['pc']<=0xbf70]
        tail_taint=set(taint);tail_reads=[]
        for x in tail:
            read,written=general_effects(x)
            if read&tail_taint:
                assert mode=='exp68' and x['pc']==0xbcd0,dict(mode=mode,pc=hex(x['pc']),asm=x['asm'],tainted_reads=sorted(read&tail_taint))
                tail_reads.append(x['pc'])
            tail_taint-=written
        assert tail_reads==([0xbcd0] if mode=='exp68' else [])
        # Future persistent logical tile resets scratch through its original
        # initialization/score loads. Conservative check before first use.
        live=set(tail_taint);overwrites=[]
        for x in [x for x in xs if 0x7dd0<=x['pc']<=0xa4a0]:
            if not live:break
            asm=canonical(x['asm']);read,written=general_effects(x)
            assert not read&live,dict(mode=mode,pc=hex(x['pc']),asm=asm,live=sorted(live))
            if written&live:overwrites.append(dict(pc=x['pc'],registers=sorted(written&live)))
            live-=written
        assert not live
        propagation[mode]=dict(passes=passes,tail_changed_reads=tail_reads,persistent_tile_reset=overwrites)
    return dict(status='CPU_COMPONENT_DFA_PASS_RUNTIME_UNTESTED',full_function_sha256=FUNCTION_SHA,
        selected=changes,score_exp_total=128,score_exp_removed=68,score_exp_remaining=60,
        acc_scale_exp_preserved=True,exp_initialized_sources=initialized,pack_store_groups=groups,
        propagation=propagation,limitations=['exp68 is 53.125% steady score exp removal, not full exp removal',
            'exp68 passes finite affine logits through 68 positions; modified row_sum can become small or zero; runtime finite checks required',
            'packzero32 sets steady P to zero with 32 MOVs and removes 32 other conversion instructions; first KV P and row_sum remain original',
            'All fixed stalls and scoreboard waits remain; NOPs retain issue/schedule positions; not recompiled speedup'])

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--artifacts',type=Path,default=P/'lp_guard_artifacts_q8193_v1')
    ap.add_argument('--out-dir',type=Path,required=True);ap.add_argument('--write',action='store_true')
    ap.add_argument('--cuobjdump',default='/usr/local/cuda/bin/cuobjdump')
    a=ap.parse_args()
    if not a.write:print('CPU plan only: keep / exp68 / packzero32 x native / skip / execute');return
    old,parents,provenance=artifacts(a.artifacts)
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    original=Path(parents['native']['cubin']).read_bytes()
    functions=parse_sections(subprocess.check_output([a.cuobjdump,'--dump-sass',parents['native']['cubin']],text=True))
    name=old['loaded_function'];xs=functions[name];checked=audit(xs)
    write_json(a.out_dir/'dataflow.json',checked)
    donor_nop=next(x for x in xs if x['asm']=='NOP' and controls(x)['rdbar']==controls(x)['wrbar']==7 and controls(x)['wait_mask']==0)
    donor_mov=next(x for x in xs if x['asm']=='MOV R5, 0x0')
    assert donor_mov['lo']==0x0000000000057802
    words=encode(xs);assert original.count(words)==1;offset=original.index(words)
    resources=subprocess.check_output([a.cuobjdump,'--dump-resource-usage',parents['native']['cubin']])
    result=dict(status='PREPARING_CPU_ONLY',GPU_launches=0,source_artifacts=str(a.artifacts.resolve()),
        source_guard_provenance=provenance,source_patch_manifest_sha256=provenance['patch_manifest_sha256'],
        full_original_cubin_sha256=sha(original),loaded_function=name,patcher_sha256=sha(Path(__file__).read_bytes()),
        dataflow_sha256=sha((a.out_dir/'dataflow.json').read_bytes()),variants=[])
    for policy in ['native','skip','execute']:
        parent=Path(parents[policy]['cubin']).read_bytes()
        before=parse_sections(subprocess.check_output([a.cuobjdump,'--dump-sass',parents[policy]['cubin']],text=True))
        for mode in COMPONENTS:
            target=checked['selected'].get(mode,{})
            expected={n:[dict(x) for x in body] for n,body in before.items()};changes=[]
            for pc,kind in target.items():
                x=before[name][pc//16];y=expected[name][pc//16];assert x==xs[pc//16]
                assert controls(x)['rdbar']==controls(x)['wrbar']==7
                if kind=='NOP':lo=donor_nop['lo'];hi=donor_nop['hi'];asm='NOP'
                else:
                    dest=next(iter(effects(x)[1]));assert dest in range(4,12)
                    lo=(donor_mov['lo']&~(255<<16))|(dest<<16);hi=donor_mov['hi'];asm=f'MOV R{dest}, 0x0'
                y.update(lo=lo,hi=(hi&~CTRL_MASK)|(x['hi']&CTRL_MASK),asm=asm)
                assert controls(y)==controls(x)
                changes.append(dict(pc=pc,before=x,after=dict(y)))
            newwords=encode(expected[name]);modified=parent[:offset]+newwords+parent[offset+len(newwords):]
            changed=[i for i,(x,y) in enumerate(zip(parent,modified)) if x!=y]
            assert len(modified)==len(parent) and {((i-offset)//16)*16 for i in changed}==set(target)
            arm=f'{mode}_o_{policy}';path=a.out_dir/(arm+'.cubin');path.write_bytes(modified)
            sass=subprocess.check_output([a.cuobjdump,'--dump-sass',str(path)],text=True);(a.out_dir/(arm+'.sass')).write_text(sass)
            actual=parse_sections(sass);assert actual==expected
            assert subprocess.check_output([a.cuobjdump,'--dump-resource-usage',str(path)])==resources
            ca=Counter(opcode(x) for x in actual[name]);cb=Counter(opcode(x) for x in before[name])
            delta={k:ca[k]-cb[k] for k in ca.keys()|cb.keys() if ca[k]!=cb[k]}
            expdelta={} if mode=='keep' else {'MUFU.EX2':-68,'NOP':68} if mode=='exp68' else {'F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C':-64,'NOP':32,'MOV':32}
            assert delta==expdelta
            result['variants'].append(dict(arm=arm,component=mode,policy=policy,cubin=str(path.resolve()),sha256=sha(modified),
                source_policy_cubin_sha256=sha(parent),changed_from_policy_parent_bytes=changed,changes=changes,
                full_function_sha256={n:sha(encode(body)) for n,body in actual.items()},resources_identical=True,
                unchanged_non_target_instructions=True,unchanged_control_fields=True,guard_bytes_identical_to_policy_parent=True,
                opcode_delta=delta,static_UTCQMMA_count=ca['UTCQMMA'],static_LDTM_count=sum(v for k,v in ca.items() if k.startswith('LDTM'))))
            write_json(a.out_dir/'manifest.json',result)
    result['status']='CPU_EXACT_SOFTMAX_COMPONENT_MATRIX_PASS_RUNTIME_PENDING';write_json(a.out_dir/'manifest.json',result)
    print(result['status'],len(result['variants']))

if __name__=='__main__':main()
