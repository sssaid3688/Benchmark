"""CPU-only dataflow audit of the real LP steady row-sum SASS; no binary writes."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from prepare_lp_correction_patch import canonical
from prepare_recompiled_corr_policy import parse_sections,encode,sha,opcode,controls,write_json

P=Path(__file__).resolve().parent


def regs(operand):
    match=re.fullmatch(r'-?(R\d+)(?:\.(.*))?',operand)
    if not match:return set(int(v) for v in re.findall(r'(?<![A-Za-z])R(\d+)\b',operand))
    first=int(match[1][1:]);width=2 if match[2] and 'F32x2' in match[2] else 1
    return set(range(first,first+width))


def effects(x):
    asm=canonical(x['asm']);pred,op,tail=re.fullmatch(r'(?:(@\S+) )?(\S+)(?: (.*))?',asm).groups()
    parts=(tail or '').split(', ');written=set();read=set()
    if op.startswith('LDTM.STAT.x32.'):
        assert len(parts)==3
        written=regs(parts[0]);start=int(parts[1][1:]);written.update(range(start,start+32))
        read=regs(parts[2])
    elif op.startswith('STTM'):
        assert len(parts)==2
        width=int(re.search(r'\.x(\d+)',op)[1]) if '.x' in op else 1
        first=int(parts[1][1:]);read=set(range(first,first+width))|regs(parts[0])
    elif op in ('FFMA2','FADD2'):
        assert parts[0].startswith('R');first=int(parts[0][1:]);written={first,first+1}
        for p in parts[1:]:read|=regs(p)
    elif op in ('MOV','SHF.L.U32','FFMA','FMUL','FADD','FMNMX3','FMNMX','FSEL','MUFU.EX2','F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C'):
        written=regs(parts[0]);assert len(written)==1
        for p in parts[1:]:read|=regs(p)
    elif op in ('R2UR','UIADD3','UISETP.NE.U32.AND','PLOP3.LUT','SYNCS.PHASECHK.TRANS64.TRYWAIT',
                'FSETP.NEU.AND','FSETP.GE.AND','BAR.ARV','FENCE.VIEW.ASYNC.T','SYNCS.ARRIVE.TRANS64.A1T0',
                'BRA','BRA.U','ULOP3.LUT','NOP'):
        for p in parts:read|=regs(p)
    else:raise AssertionError(f'Unreviewed operand semantics: {asm}')
    assert not pred or not written,'Predicated register write requires conservative merge'
    return read,written


def audit(xs):
    by={x['pc']:x for x in xs}
    # Fixed PCs are permitted only with the exact full loaded-function SHA.
    assert sha(encode(xs))=='53669f419badbb2cda14d2b69a4c503b7a531083a3596abd4a33af624b5b44d2'
    region=[x for x in xs if 0xa4e0<=x['pc']<=0xbc90]
    adds=[x for x in region if opcode(x)=='FADD2'];assert len(adds)==64
    assert canonical(by[0xba80]['asm'])=='FMUL R148, R152, R147'
    assert canonical(by[0xbc50]['asm'])=='FADD R147, R102, R103'
    assert canonical(by[0xa4a0]['asm'])=='FADD R147, R12, R13'
    selected=adds+[by[0xba80],by[0xbc50]];pcs={x['pc'] for x in selected}
    assert len(pcs)==66
    assert all(controls(x)['rdbar']==controls(x)['wrbar']==7 for x in selected)
    assert all(not x['asm'].startswith('@') for x in selected)
    # Conservative difference propagation for removed arithmetic. If any
    # unchanged instruction consumes a changed value, it must be explicitly
    # whitelisted as final row-sum output; all P/scale/store/barrier consumers
    # inside steady KV must remain identical.
    taint=set();passes=[]
    for iteration in range(2):
        violations=[];reads_changed=[]
        for x in region:
            read,written=effects(x)
            if x['pc'] in pcs:
                reads_changed.append(dict(pc=x['pc'],changed_sources=sorted(read&taint)))
                taint|=written
            else:
                if read&taint:violations.append(dict(pc=hex(x['pc']),asm=x['asm'],changed_sources=sorted(read&taint)))
                taint-=written
        assert not violations,violations
        passes.append(dict(iteration=iteration,unchanged_consumers_of_changed_value=violations,taint_at_backedge=sorted(taint)))
    # The recurrent carried value R147 has exactly the initial sum definition,
    # this one steady update, and final shared-memory publication in the role.
    accesses=[dict(pc=x['pc'],asm=x['asm']) for x in xs if 0xa4a0<=x['pc']<=0xbcd0 and re.search(r'(?<![A-Za-z])R147\b',x['asm'])]
    assert [x['pc'] for x in accesses]==[0xa4a0,0xba80,0xbc50,0xbcd0]
    assert canonical(by[0xbcd0]['asm'])=='STS [R2+0x13c], R147'
    assert canonical(by[0xbc90]['asm'])=='BRA.U UP1, 0xa4e0'
    first=[x for x in xs if 0x9680<=x['pc']<=0xa490 and opcode(x)=='FADD2'];assert len(first)==63
    # All out-of-line waits reached by this role use only unaffected low
    # registers or phase R146/R150. Their backedges cannot escape the waits.
    side_waits=[]
    for begin,end,returned in ((0xf7c0,0xf810,0x7ef0),(0xf820,0xf870,0x7f50),
                               (0xf8e0,0xf930,0xa520),(0xf940,0xf990,0xbc70),(0xf9a0,0xf9f0,0xbf00)):
        block=[x for x in xs if begin<=x['pc']<=end]
        assert all(not (regs(x['asm'])&taint) for x in block)
        assert canonical(block[-1]['asm'])==f'BRA 0x{returned:x}'
        for x in block[:-1]:
            if opcode(x)=='BRA':assert canonical(x['asm'])==f'@!P0 BRA 0x{begin:x}'
        side_waits.append(dict(first_pc=begin,last_pc=end,returns_to_pc=returned,tainted_register_references=0))
    tail=[x for x in xs if 0xbca0<=x['pc']<=0xbf70]
    tail_refs=[x for x in tail if regs(x['asm'])&taint]
    assert [x['pc'] for x in tail_refs]==[0xbcd0]
    assert canonical(by[0xbeb0]['asm'])=='@!P0 BRA 0x7dd0'
    # Before the next logical tile can consume these scratch registers, its
    # first-KV load/mask definitions overwrite every one. That prefix has
    # only branch diamonds over barriers, no bypass around a defining load.
    live=set(taint);overwrite=[]
    for x in [x for x in xs if 0x7dd0<=x['pc']<=0xa4a0]:
        if not live:break
        asm=canonical(x['asm']);op=opcode(x)
        if op.startswith('LDTM.x'):
            match=re.fullmatch(r'LDTM.x(\d+) R(\d+), (.*)',asm);assert match
            written=set(range(int(match[2]),int(match[2])+int(match[1])));read=regs(match[3])
        else:
            match=re.match(r'(?:@\S+ )?\S+ (R\d+), (.*)',asm)
            written=regs(match[1]) if match and not asm.startswith('@') else set()
            read=regs(match[2]) if match else regs(asm)
        assert not read&live,dict(pc=hex(x['pc']),asm=asm,live=sorted(live))
        if written&live:overwrite.append(dict(pc=x['pc'],registers=sorted(written&live),asm=x['asm']))
        live-=written
    assert not live
    prefix_branches={x['pc']:canonical(x['asm']) for x in xs
        if 0x7dd0<=x['pc']<=overwrite[-1]['pc'] and opcode(x).startswith('BRA')}
    assert prefix_branches=={0x7ee0:'@!P0 BRA 0xf7c0',0x7f40:'@!P0 BRA 0xf820',
        0x7fd0:'BRA.U UP0, 0x8020',0x7fe0:'BRA.U UP2, 0x8040',0x8010:'BRA 0x8040'}
    assert all(not (regs(x['asm'])&taint) for x in xs if 0x7fd0<=x['pc']<0x8040)
    assert canonical(by[0x7d60]['asm'])=='UMOV UR19, URZ'
    assert not any(re.match(r'(?:@\S+ )?\S+ UR19[, ]',canonical(x['asm'])) for x in xs if 0x7d60<x['pc']<=0xbeb0)
    return dict(status='CPU_STEADY_ROWSUM_DFA_PASS_NO_BINARY_PATCH',GPU_launches=0,
        full_function_sha256=sha(encode(xs)),selected_count=66,
        selected_opcode_counts=dict(Counter(opcode(x) for x in selected)),
        selected=sorted(selected,key=lambda x:x['pc']),fixed_initial_sum_instruction=by[0xa4a0],
        preserved_first_reduction_FADD2_count=len(first),old_sum_scaled_instruction=by[0xba80],
        final_sum_publication=by[0xbcd0],steady_R147_accesses=accesses,
        dataflow_passes=passes,steady_opcode_counts=dict(Counter(opcode(x) for x in region)),
        side_wait_audits=side_waits,tail_changed_read_only_final_sum_store=True,
        next_work_tile_scratch_overwrite=overwrite,old_sum_pair_high_register_zero=dict(definition=by[0x7d60],copy=by[0xba20]),
        next_work_prefix_branch_audit=prefix_branches,
        intended_semantics='Freeze R147 to each logical work tile first-KV finite row sum, preserving all P values, acc_scale, row_max and O policy decisions; final normalization deliberately changes FA output.',
        interpretation='A future fixed-schedule NOP variant would retain control/wait/stall bits and all non-target bytes. It measures removing selected functional work under the original schedule, not fully recompiled optimized row-sum cost. No such patch is written here.',
        remaining_checks=['Prove initial sum is finite positive for targeted smoke inputs and require output finite',
            'Compare matched forced skip and forced execute O policies separately; verify loaded words and dynamic MMA/TMA counters'])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sass',type=Path,default=P/'lp_ncu_extracted_elf_cpu_v1/baseline.sass')
    p.add_argument('--output',type=Path)
    a=p.parse_args();functions=parse_sections(a.sass.read_text());assert len(functions)==1
    result=audit(next(iter(functions.values())))
    if a.output:assert not a.output.exists();write_json(a.output,result)
    print(json.dumps({k:result[k] for k in ('status','selected_count','selected_opcode_counts','dataflow_passes','remaining_checks')},indent=2))


if __name__=='__main__':main()
