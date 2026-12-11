"""CPU-only audit of actual wide constant-P smoke; no source/binary changes."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from prepare_recompiled_corr_policy import parse_sections,encode,sha,opcode
from prepare_lp_correction_patch import canonical
from run_smoke import loop_structure

EXPECTED=['1748e4dc6faa75680b2ac3c7f4d6f093f0b171bbc7c65bbecf9629c006769e2e',
          '09dcd55b5c5a1330802dceffbde6aab54189b437982ee73dc6e1fc9f47be2bb8']

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--smoke',type=Path,default=HERE/'smoke_v2')
    ap.add_argument('--output',type=Path,default=HERE/'actual_v1_audit.json')
    a=ap.parse_args();assert not a.output.exists()
    rows=[];bodies=[];structures=[]
    for arm,digest in zip(['oneadd_keep_loads','oneadd_zero_bypass_score'],EXPECTED):
        p=a.smoke/arm;rec=json.loads((p/'worker.json').read_text())
        assert rec['status']=='PASS_BYPASS_SOURCE_DIAGNOSTIC_AOT_EXPORTED'
        text=(p/'compiled.sass').read_text();sections=parse_sections(text);assert len(sections)==1
        name,xs=next(iter(sections.items()));assert sha(encode(xs))==digest==rec['function_sha256']
        assert (p/'compiled.cubin').read_bytes().count(encode(xs))==1
        assert sha((p/'compiled.cubin').read_bytes())==rec['cubin_sha256']
        st=loop_structure(text);assert len(st['softmax_loop_candidates'])==1
        loop=st['softmax_loop_candidates'][0];ops=Counter(opcode(x) for x in xs)
        assert not any(k.startswith(('LDL','STL')) for k in ops)
        rows.append(dict(arm=arm,function_sha256=digest,cubin_sha256=rec['cubin_sha256'],
                         full_instruction_count=len(xs),resource_usage=rec['resources'],
                         loop_start_pc=loop['start_pc'],loop_backedge_pc=loop['backedge_pc'],
                         loop_instruction_count=len(loop['region']),loop_opcode_counts=loop['opcode_counts'],
                         finite=rec['finite'],repeat=rec['repeat_bitwise_equal'],AOT_roundtrip=rec['AOT_roundtrip_bitwise_equal']))
        bodies.append(xs);structures.append(loop)
    old,new=bodies;by={x['pc']:x for x in new};loop=structures[1]
    assert (loop['start_pc'],loop['backedge_pc'])==(0xa530,0xa910)
    assert [len(s['region']) for s in structures]==[235,63]
    def exact(pc,asm):assert canonical(by[pc]['asm'])==asm,(hex(pc),by[pc]['asm'])
    exact(0xa5c0,'IMAD.MOV.U32 R4, RZ, RZ, 0x3f800000')
    exact(0xa610,'F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C R4, R4, R4, RZ')
    exact(0xa640,'PRMT R4, R4, 0x5410, R4')
    # Symbolic provenance, without relying on a guessed hardware counter unit.
    # Only candidate constants/copies/pack are propagated; every P store must
    # receive the replicated FP8(1) token in all eight source registers.
    state={};stores=[]
    for x in loop['region']:
        asm=canonical(x['asm']);op=opcode(x)
        m=re.fullmatch(r'IMAD.MOV.U32 R(\d+), RZ, RZ, 0x3f800000',asm)
        if m:state[int(m[1])]='f32_one';continue
        if x['pc']==0xa610:
            assert state.get(4)=='f32_one';state[4]='fp8_one_pair';continue
        if x['pc']==0xa640:
            assert state.get(4)=='fp8_one_pair';state[4]='fp8_one_four';continue
        m=re.fullmatch(r'(?:MOV|IMAD.MOV.U32) R(\d+), (?:RZ, RZ, )?R(\d+)(?:\.reuse)?',asm)
        if m:
            dst,src=map(int,m.groups())
            if src in state:state[dst]=state[src]
            else:state.pop(dst,None)
            continue
        if op=='STTM.x8':
            m=re.search(r', R(\d+)$',asm);first=int(m[1]);payload=[state.get(r) for r in range(first,first+8)]
            assert payload==['fp8_one_four']*8,(hex(x['pc']),payload)
            stores.append(dict(pc=x['pc'],source_registers=list(range(first,first+8)),payload='eight 32-bit words, each four FP8(1) values'))
            continue
        if op.startswith('STTM'):continue
        # In this hash-bound region remaining writes to tracked general
        # registers are phase/address/loop setup, never P payload consumers.
        m=re.match(r'(?:@\S+ )?\S+ R(\d+),',asm)
        if m:state.pop(int(m[1]),None)
    assert len(stores)==4
    static=[]
    for op in ['UTCQMMA','UTCCP.T.S.4x32dp128bit','UTMALDG.3D','UTMASTG.4D','UTCBAR']:
        left=[x for x in old if opcode(x)==op];right=[x for x in new if opcode(x)==op]
        assert len(left)==len(right)
        static.append(dict(opcode=op,control_count=len(left),bypass_count=len(right),
                           sequence_assembly_equal=[canonical(x['asm']) for x in left]==[canonical(x['asm']) for x in right],
                           sequence_instruction_bytes_equal=encode(left)==encode(right)))
    loads=[x for x in new if opcode(x)=='LDTM.x32'];assert len(loads)==4 and all(x['pc']<0xa530 for x in loads)
    result=dict(status='PASS_CPU_ACTUAL_WIDE_CONSTANT_P_AUDIT',GPU_launches=0,rows=rows,
                first_KV_four_score_loads_retained=loads,steady_score_loads=0,steady_scalar_ADD=0,
                steady_FP8_pack=1,steady_P_stores=stores,static_producer_sequences=static,
                strict_score_load_only=False,dynamic_QK_PV_work_retention_proven=False,
                note='Static producer instruction preservation is not dynamic-work proof. Wide constant-P ablation changes score loads, ADD, packing, operand values and compiler schedule; actual counters remain required.')
    a.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ['status','steady_score_loads','steady_scalar_ADD','steady_FP8_pack','static_producer_sequences']},indent=2))

if __name__=='__main__':main()
