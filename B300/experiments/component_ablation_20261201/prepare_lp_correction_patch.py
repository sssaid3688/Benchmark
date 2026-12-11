"""CPU-only audit/patch of BOTH LP MXFP8 correction guards, never CUDA/JIT.

NCU text audit works locally. Binary preparation needs an already exported
cubin, its loaded baseline NCU report, and optionally a CuTe host object with
that exact cubin embedded once. Only two branch predicate nibbles may change.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess

from prepare_recompiled_corr_policy import controls,encode,opcode,parse_sections,sha,write_json

P=Path(__file__).resolve().parent


def parse_ncu(text):
    rows=[]
    for line in text.splitlines():
        m=re.match(r'^\s*(0x[0-9a-f]+)\s+(.*?)\s*$',line)
        if m:rows.append(dict(address=int(m[1],16),asm=m[2]))
    assert rows
    base=rows[0]['address']
    assert all(r['address']==base+i*16 for i,r in enumerate(rows))
    for row in rows:
        row['pc']=row['address']-base
        # NCU reports absolute branch addresses; cubin SASS uses function PCs.
        row['asm']=re.sub(r'0x[0-9a-f]+',lambda m:('0x'+format(int(m[0],16)-base,'x'))
            if base<=int(m[0],16)<=rows[-1]['address'] else m[0],row['asm'])
    return rows,base


def canonical(asm):
    text=re.sub(r'\s+',' ',asm.replace('.reuse','')).strip()
    # NCU 2025.3 and CUDA 13 cuobjdump format these same native operands
    # differently. Raw function bytes must independently match the report.
    text=re.sub(r'\btmem, (\[[^\]]+\])',r'tmem\1',text)
    m=re.fullmatch(r'((?:@\S+ )?UTMA(?:LDG|STG)\.[A-Za-z0-9.]+) (desc\[[^\]]+\]), (\[[^\]]+\]), (\[[^\]]+\])',text)
    if m:text=f'{m[1]} {m[3]}, {m[4]}, {m[2]}'
    text=re.sub(r'(RET\.REL\.NODEC R\d+), (0x[0-9a-f]+)',r'\1 \2',text)
    return text


def audit_guards(xs):
    by_pc={x['pc']:x for x in xs};candidates=[]
    for index,guard in enumerate(xs):
        branch=re.fullmatch(r'@!(P[0-6]) BRA (0x[0-9a-f]+)',canonical(guard['asm']))
        if not branch:continue
        pred=branch[1];target=int(branch[2],16)
        if target<=guard['pc'] or target not in by_pc:continue
        body=[x for x in xs if guard['pc']<x['pc']<target]
        counts=Counter(opcode(x) for x in body)
        if counts.get('LDTM.x16')!=8 or counts.get('STTM.x16')!=8 or counts.get('FMUL2')!=64:continue
        assert counts==dict(R2UR=2,**{'LDTM.x16':8,'FMUL2':64,'STTM.x16':8,'FENCE.VIEW.ASYNC.T':1})
        assert len(body)==83 and opcode(body[-1])=='FENCE.VIEW.ASYNC.T'
        cmp,vote,nonzero=map(lambda x:canonical(x['asm']),xs[index-3:index])
        m=re.fullmatch(r'FSETP.GEU.AND '+pred+r', PT, (R\d+), 1, PT',cmp)
        assert m;scale=m[1]
        m=re.fullmatch(r'VOTE.ANY (R\d+), PT, !'+pred,vote);assert m;vote_reg=m[1]
        assert nonzero==f'ISETP.NE.U32.AND {pred}, PT, {vote_reg}, RZ, PT'
        scale_load=xs[index-5]
        assert canonical(scale_load['asm']).startswith('LDTM '+scale+', tmem[')
        assert opcode(xs[index-6]).startswith('BAR.SYNC'), 'Original stats handshake must precede scale load'
        assert opcode(xs[index-4])=='NOP'
        assert opcode(by_pc[target])=='SYNCS.ARRIVE.TRANS64.A1T0'
        # Each 16-column fragment must contain exactly one load, eight paired
        # multiplies consuming that fragment/scale, and the matching store.
        assert re.fullmatch(r'R2UR UR4, R\d+',canonical(body[0]['asm']))
        assert canonical(body[1]['asm'])==canonical(body[0]['asm']).replace('UR4','UR5',1)
        fragment_offsets=[]
        for chunk in range(8):
            part=body[2+chunk*10:2+(chunk+1)*10]
            lm=re.fullmatch(r'LDTM.x16 (R\d+), tmem\[UR4\+(0x[0-9a-f]+)\]',canonical(part[0]['asm']))
            assert lm;reg=int(lm[1][1:]);offset=int(lm[2],16)
            fragment_offsets.append(offset)
            for j,item in enumerate(part[1:9]):
                dest='R'+str(reg+2*j)
                assert canonical(item['asm'])==f'FMUL2 {dest}, {dest}.F32x2.HI_LO, {scale}.F32'
            assert canonical(part[9]['asm']) in (f'STTM.x16 tmem[UR5+0x{offset:x}], R{reg}',f'STTM.x16 tmem[UR4+0x{offset:x}], R{reg}')
        assert fragment_offsets in ([0x100+i*16 for i in range(8)],[0x180+i*16 for i in range(8)])
        stage=0 if fragment_offsets[0]==0x100 else 1
        assert canonical(by_pc[target]['asm'])==f'SYNCS.ARRIVE.TRANS64.A1T0 RZ, [UR41+0x{0x80+stage*8:x}], RZ'
        if 'lo' in guard:
            assert (guard['lo']>>12)&15==8+int(pred[1:])
            assert controls(guard)['wrbar']==controls(guard)['rdbar']==7
        candidates.append(dict(stage=stage,guard_pc=guard['pc'],target_pc=target,guard=guard,
            scale_load=scale_load,predicate=pred,scale_register=scale,body_counts=dict(counts),
            body_first_pc=body[0]['pc'],body_last_pc=body[-1]['pc'],fragment_offsets=fragment_offsets,
            handshake_before=xs[index-6],release_after=by_pc[target]))
    assert len(candidates)==2 and [r['stage'] for r in candidates]==[0,1], 'Exactly both Q-stage correction guards must be found'
    # No additional vote-controlled correction instance may be silently missed.
    assert sum(opcode(x)=='VOTE.ANY' for x in xs)==2
    first,second=candidates
    backedge=by_pc[second['target_pc']+32]
    m=re.fullmatch(r'BRA.U UP0, (0x[0-9a-f]+)',canonical(backedge['asm']));assert m
    loop_start=int(m[1],16);assert loop_start<first['scale_load']['pc']
    assert canonical(by_pc[first['target_pc']+16]['asm'])=='UIADD3 UR9, UPT, UPT, UR9, 0x1, URZ'
    assert canonical(by_pc[first['target_pc']+32]['asm'])=='UISETP.NE.U32.AND UP0, UPT, UR9, -0x1, UPT'
    assert canonical(by_pc[first['target_pc']+48]['asm'])=='SYNCS.ARRIVE.TRANS64.A1T0 RZ, [UR41+0xe8], RZ'
    assert canonical(by_pc[second['target_pc']+16]['asm'])=='SYNCS.ARRIVE.TRANS64.A1T0 RZ, [UR41+0xe0], RZ'
    assert canonical(by_pc[loop_start-16]['asm'])=='UIADD3 UR9, UPT, UPT, URZ, -UR4, URZ'
    outer=[]
    for instruction in xs:
        branch=re.fullmatch(r'BRA.U !UP0, (0x[0-9a-f]+)',canonical(instruction['asm']))
        if branch and instruction['pc']>backedge['pc']:
            dest=int(branch[1],16)
            if loop_start-0x1000<dest<loop_start:outer.append((instruction,dest))
    assert len(outer)==1,'Persistent correction outer loop must be identified separately'
    assert opcode(by_pc[outer[0][1]])=='UIMAD.WIDE'
    return dict(status='BOTH_Q_STAGE_GUARDS_STRUCTURALLY_AUDITED',guards=candidates,
        loop=dict(start_pc=loop_start,backedge_pc=backedge['pc'],body_stages=[0,1],
            counter='UR9 initialized to -N, incremented after stage0, loop while UR9 != -1',
            dynamic_scope='Both guards execute N-1 times per logical work tile; first KV iteration has no correction. Outer persistent loop repeats for later work tiles.'),
        persistent_outer_loop=dict(start_pc=outer[0][1],backedge_pc=outer[0][0]['pc'],
            contains='Both Q correction stages, N-1 loop, final normalization/SMEM epilogue and work-tile scheduler update',
            interpretation='Logical work tiles are reused by physical CTAs; never equate H*ceil(S/256) with launch grid size'),
        preserved=['stats BAR before scale TMEM load','scale load/compare/ballot','all eight rescale fragments','TMEM store fence when body runs','S/P/O pipeline and opposite-stage stats releases','outer work scheduler and MMA/TMA'],
        per_executed_stage_warp_logical_bytes=dict(TMEM_read=32*128*4,TMEM_write=32*128*4),
        all_static_opcode_counts=dict(Counter(opcode(x) for x in xs)))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--ncu-sass',type=Path,default=P/'lp_fa4_comparison/lp_baseline_ncu170100_kernel_sass.txt')
    ap.add_argument('--cubin',type=Path);ap.add_argument('--ncu-report',type=Path);ap.add_argument('--host-object',type=Path)
    ap.add_argument('--out-dir',type=Path,required=True);ap.add_argument('--write',action='store_true')
    ap.add_argument('--cuobjdump',default='/usr/local/cuda/bin/cuobjdump')
    args=ap.parse_args();xs,base=parse_ncu(args.ncu_sass.read_text());audit=audit_guards(xs)
    summary=dict(status='NCU_TEXT_AUDIT_CPU_ONLY',source_sha256=sha(args.ncu_sass.read_bytes()),
        instruction_count=len(xs),observed_address_base=base,audit=audit,GPU_launches=0)
    if not args.write:
        print(json.dumps(dict(status=summary['status'],instruction_count=len(xs),
            guards=[dict(stage=g['stage'],guard_pc=hex(g['guard_pc']),target_pc=hex(g['target_pc'])) for g in audit['guards']],
            binary_patch_written=False,GPU_launches=0),indent=2));return
    assert not args.out_dir.exists();args.out_dir.mkdir(parents=True)
    write_json(args.out_dir/'ncu_text_audit.json',summary)
    if args.cubin is None:return
    assert args.ncu_report is not None,'Exact loaded-code report required before writing patched binaries'
    raw=args.cubin.read_bytes();assert raw.startswith(b'\x7fELF')
    dumped=subprocess.check_output([args.cuobjdump,'--dump-sass',str(args.cubin)],text=True)
    functions=parse_sections(dumped);report=args.ncu_report.read_bytes()
    candidates=[]
    for name,body in functions.items():
        words=encode(body)
        if report.count(words)==1:
            try:checked=audit_guards(body)
            except AssertionError:continue
            candidates.append((name,body,words,checked))
    assert len(candidates)==1,'Need exactly one full loaded native kernel with BOTH audited correction guards'
    name,body,words,checked=candidates[0]
    assert len(body)==len(xs)
    assert [canonical(x['asm']) for x in body]==[canonical(x['asm']) for x in xs], 'NCU source and cubin disassembly differ'
    assert raw.count(words)==1;start=raw.index(words)
    resources=subprocess.check_output([args.cuobjdump,'--dump-resource-usage',str(args.cubin)])
    before_functions={n:sha(encode(v)) for n,v in functions.items()}
    host=args.host_object.read_bytes() if args.host_object else None
    if host is not None:assert host.count(raw)==1,'Host object must embed the complete exact baseline cubin once'
    result=dict(status='PREPARING_CPU_ONLY',baseline_cubin=str(args.cubin),baseline_cubin_sha256=sha(raw),
        reference_ncu_report_sha256=sha(report),loaded_function=name,loaded_function_sha256=sha(words),
        exact_loaded_function_occurrences=1,audit=checked,variants=[],GPU_launches=0)
    for policy,nibble in (('native',None),('skip',7),('execute',15)):
        modified=bytearray(raw);expected={n:[dict(x) for x in v] for n,v in functions.items()};changes=[]
        if nibble is not None:
            for guard in checked['guards']:
                x=guard['guard'];new_lo=(x['lo']&~(15<<12))|(nibble<<12)
                off=start+x['pc'];modified[off:off+8]=new_lo.to_bytes(8,'little')
                y=expected[name][x['pc']//16];y['lo']=new_lo
                y['asm']=('' if policy=='skip' else '@!PT ')+f"BRA 0x{guard['target_pc']:x}"
                assert controls(y)==controls(x) and y['hi']==x['hi']
                changes.append(dict(stage=guard['stage'],pc=x['pc'],file_offset=off+1,before=x,after=y))
        modified=bytes(modified);differences=[i for i,(a,b) in enumerate(zip(raw,modified)) if a!=b]
        assert differences==sorted(c['file_offset'] for c in changes)
        file=args.out_dir/(policy+'.cubin');file.write_bytes(modified)
        actual=parse_sections(subprocess.check_output([args.cuobjdump,'--dump-sass',str(file)],text=True))
        assert actual==expected
        assert subprocess.check_output([args.cuobjdump,'--dump-resource-usage',str(file)])==resources
        entry=dict(policy=policy,cubin=str(file.resolve()),sha256=sha(modified),changed_bytes=differences,changes=changes,
            full_function_sha256={n:sha(encode(v)) for n,v in actual.items()},resources_identical=True,
            all_non_guard_bytes_identical=True,guard_count=2,original_cubin_embedded_in_host_object=args.host_object is not None)
        if host is not None:
            position=host.index(raw);obj=host[:position]+modified+host[position+len(raw):]
            assert len(obj)==len(host)
            assert [i for i,(a,b) in enumerate(zip(host,obj)) if a!=b]==[position+i for i in differences]
            objfile=args.out_dir/(policy+'.o');objfile.write_bytes(obj)
            entry.update(host_object=str(objfile.resolve()),host_object_sha256=sha(obj),host_object_embedded_cubin_offset=position,
                host_launcher_and_parameter_metadata_unchanged=True)
        result['variants'].append(entry);write_json(args.out_dir/'patch_manifest.json',result)
    result['status']='EXACT_TWO_GUARD_PATCH_CPU_PASS_RUNTIME_PENDING'
    result['untouched_functions']={n:h for n,h in before_functions.items() if n!=name}
    write_json(args.out_dir/'patch_manifest.json',result)
    print(json.dumps(dict(status=result['status'],variants=len(result['variants']),GPU_launches=0),indent=2))


if __name__=='__main__':main()
