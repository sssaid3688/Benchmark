"""CPU-only symbolic score -> scalar +1 -> FP8 packing -> TMEM audit."""
import argparse
from collections import Counter
from itertools import product
import json
from pathlib import Path
import re
import struct
import sys

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'lp_timeline_rowsum_cpu_v1'))
from prepare_lp_correction_patch import canonical
from prepare_recompiled_corr_policy import parse_sections,encode,sha,opcode,write_json
from audit_probe_rowsum import effects,unpack

ONEADD_SHA='1748e4dc6faa75680b2ac3c7f4d6f093f0b171bbc7c65bbecf9629c006769e2e'


def audit(xs):
    digest=sha(encode(xs));assert digest==ONEADD_SHA,('Unreviewed function',digest)
    by={x['pc']:x for x in xs};region=[x for x in xs if 0xa530<=x['pc']<=0xb3d0]
    counts=Counter(opcode(x) for x in region)
    assert counts['LDTM.x32']==4 and counts['FADD']==128
    assert counts['F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C']==64 and counts['STTM.x8']==4
    assert not any(k.startswith(('MUFU.EX2','FMNMX','FADD2','FFMA2')) for k in counts)
    assert canonical(by[0xa500]['asm'])=='FADD R109, R12, R13'
    assert canonical(by[0xb410]['asm'])=='STS [R0+0x13c], R109'
    assert not any(109 in (effects(x)[0]|effects(x)[1]) for x in region)
    assert canonical(by[0xa520]['asm'])=='UMOV UR11, URZ'
    assert canonical(by[0xa580]['asm'])=='UIADD3 UR11, UPT, UPT, UR11, 0x1, URZ'
    assert canonical(by[0xa5b0]['asm'])=='UISETP.NE.U32.AND UP1, UPT, UR11, UR13, UPT'
    assert canonical(by[0xb3d0]['asm'])=='BRA.U UP1, 0xa530'
    assert canonical(by[0xa510]['asm'])=='BRA.U !UP1, 0xb3e0'
    assert canonical(by[0xa4e0]['asm'])=='UISETP.GE.AND UP1, UPT, UR13, 0x1, UPT'
    assert canonical(by[0xa7f0]['asm'])=='HFMA2 R115, -RZ, RZ, 1.875, 0'
    # The packed half immediate 1.875:0 encodes the FP32 word 0x3f800000.
    one_bits=(int.from_bytes(struct.pack('<e',1.875),'little')<<16)
    assert one_bits==0x3f800000 and struct.unpack('<f',struct.pack('<I',one_bits))[0]==1.0
    wait_defs={0xa560:(0xf030,0xf080,0xa570),0xb3a0:(0xf090,0xf0e0,0xb3b0)}
    for call,(begin,end,ret) in wait_defs.items():
        assert canonical(by[call]['asm'])==f'@!P0 BRA 0x{begin:x}'
        assert canonical(by[end]['asm'])==f'BRA 0x{ret:x}'
        assert [canonical(by[pc]['asm']) for pc in range(begin,end,16) if opcode(by[pc])=='BRA']==[f'@!P0 BRA 0x{begin:x}']
    assert {x['pc'] for x in region if opcode(x).startswith('BRA')}=={0xa560,0xb3a0,0xb3d0}

    def ordinary(x,state):
        read,written=effects(x)
        unexpected={r:state[r] for r in read if r in state and state[r]['kind'] in ('score','add','pack')}
        assert not unexpected,dict(pc=hex(x['pc']),asm=x['asm'],unexpected_consumers=unexpected)
        # Only barriers/NOP are predicated in this loop; no predicated GPR write.
        assert not unpack(x)[0] or not written,x
        for r in written:state.pop(r,None)

    def run(state,epoch,wait_choices):
        state=dict(state);loaded=[];added=[];converted=[];stored=[];lineage={};scale_store=[];pack_words=[]
        for x in region:
            pc=x['pc'];pred,op,parts=unpack(x)
            if op=='LDTM.x32':
                assert not pred;start=int(parts[0][1:]);base=len(loaded)
                for offset in range(32):
                    token=base+offset;loaded.append(token)
                    state[start+offset]=dict(kind='score',epoch=epoch,tokens=[token])
                    lineage[token]=dict(token=token,load_pc=pc,load_register=start+offset)
            elif op=='FADD':
                assert not pred and parts[-1]=='1' and len(parts)==3
                dest=int(parts[0][1:]);src=int(parts[1][1:]);value=state.get(src)
                assert value and value['kind']=='score' and value['epoch']==epoch,(pc,value)
                token,=value['tokens'];added.append(token)
                lineage[token].update(add_pc=pc,add_source_register=src,add_destination_register=dest)
                state[dest]=dict(kind='add',epoch=epoch,tokens=[token])
            elif op=='F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C':
                assert not pred;values=[]
                for operand in parts[1:3]:
                    value=state.get(int(operand[1:]));assert value and value['kind']=='add' and value['epoch']==epoch,(pc,operand,value)
                    token,=value['tokens'];converted.append(token);values.append(token)
                    lineage[token].update(convert_pc=pc,convert_source_register=int(operand[1:]))
                if parts[3]!='RZ':
                    carry=state.get(int(parts[3][1:]));assert carry and carry['kind']=='pack' and carry['epoch']==epoch and len(carry['tokens'])==2,(pc,carry)
                    values+=carry['tokens']
                assert len(set(values))==len(values)
                state[int(parts[0][1:])]=dict(kind='pack',epoch=epoch,tokens=values)
            elif op=='STTM.x8':
                assert not pred;start=int(parts[1][1:])
                for r in range(start,start+8):
                    value=state.get(r);assert value and value['kind']=='pack' and value['epoch']==epoch and len(value['tokens'])==4,(pc,r,value)
                    stored+=value['tokens'];pack_words.append(dict(store_pc=pc,register=r,tokens=value['tokens']))
                    for token in value['tokens']:lineage[token].update(store_pc=pc,store_register=r)
            elif op=='HFMA2':
                assert pc==0xa7f0;state[115]=dict(kind='constant_fp32_one',epoch=epoch,tokens=[])
            elif op=='STTM':
                assert pc==0xa8e0 and state.get(int(parts[1][1:]),{}).get('kind')=='constant_fp32_one'
                scale_store.append(dict(pc=pc,asm=x['asm'],value_bits=hex(one_bits)))
            else:ordinary(x,state)
            if pc in wait_defs and wait_choices[list(wait_defs).index(pc)]:
                begin,end,_=wait_defs[pc]
                for sidepc in range(begin,end+1,16):ordinary(by[sidepc],state)
                stable=dict(state)
                for sidepc in range(begin,end+1,16):ordinary(by[sidepc],state)
                assert state==stable
        expect=Counter(range(128))
        assert Counter(loaded)==Counter(added)==Counter(converted)==Counter(stored)==expect
        assert len(scale_store)==1 and len(pack_words)==32
        return state,dict(epoch=epoch,wait_choices=list(wait_choices),loaded_score_scalars=len(loaded),oneadd_scalar_count=len(added),converted_scalar_count=len(converted),stored_scalar_count=len(stored),scale_store=scale_store,lineage=[lineage[i] for i in range(128)],packed_words=pack_words)

    # Every combination of entering/bypassing each wait is checked across two
    # successive KV iterations, so no old payload can satisfy a current use.
    paths=[];example=None
    for first_waits in product((False,True),repeat=2):
        state,first=run({},0,first_waits)
        for second_waits in product((False,True),repeat=2):
            _,second=run(state,1,second_waits)
            paths.append(dict(first_waits=list(first_waits),second_waits=list(second_waits),status='PASS_CURRENT_ITERATION_LOAD_PROVENANCE'))
            if example is None:example=first
    return dict(status='CPU_ACTUAL_ONEADD_LOAD_ADD_CONVERT_STORE_DFA_PASS',GPU_launches=0,
        function_sha256=digest,steady_start_pc=0xa530,steady_backedge_pc=0xb3d0,steady_opcode_counts=dict(counts),
        all_128_scores_loaded_added_once_converted_once_stored_once=True,control_path_pairs=paths,
        first_iteration_sum_retained=dict(definition=by[0xa500],publication=by[0xb410],no_steady_R109_access=True),
        every_steady_scale_publication_is_fp32_one=example['scale_store'],lineage=example['lineage'],packed_words=example['packed_words'],
        first_iteration_opcode_counts=dict(Counter(opcode(x) for x in xs if 0x7ff0<=x['pc']<=0xa500)),
        interpretation='Each lane executes 128 real scalar S+1 operations on current TMEM-loaded score elements and packs all 128 values into the original 32 FP8 words written by four x8 TMEM stores. The steady row sum is frozen and acc_scale is FP32 one.',
        limitations=['This is an intentionally incorrect FA diagnostic, not a correctness result.',
                    'Whole source recompilation changes register allocation, schedule, instruction count, and possibly resources; not an exact one-instruction binary patch.',
                    'TMEM token indices are per-lane load positions, not a reconstructed logical row/column map.',
                    'All loop paths in this exact static body are checked; complete runtime MMA/TMEM counters and loaded-cubin identity are separate gates.'])


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--sass',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    sections=parse_sections(a.sass.read_text());assert len(sections)==1
    result=audit(next(iter(sections.values())));result['sass_sha256']=sha(a.sass.read_bytes());result['auditor_sha256']=sha(Path(__file__).read_bytes())
    assert not a.output.exists();write_json(a.output,result)
    print(json.dumps({k:result[k] for k in ('status','function_sha256','all_128_scores_loaded_added_once_converted_once_stored_once')},indent=2))


if __name__=='__main__':main()
