"""CPU-only exact LP steady-row-sum keep/freeze x O-policy matrix.

Freeze replaces the audited 66 arithmetic instructions by ordinary NOPs with
unchanged scheduling fields, retaining the first-KV row sum. No compile/GPU.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess

from audit_lp_rowsum_cpu import audit
from prepare_recompiled_corr_policy import parse_sections,encode,sha,write_json,controls,opcode
from run_lp_guard_policy import artifacts

P=Path(__file__).resolve().parent
CTRL_MASK=((1<<17)-1)<<41


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--artifacts',type=Path,default=P/'lp_guard_artifacts_q8193_v1')
    p.add_argument('--out-dir',type=Path,required=True);p.add_argument('--write',action='store_true')
    p.add_argument('--cuobjdump',default='/usr/local/cuda/bin/cuobjdump')
    a=p.parse_args()
    if not a.write:
        print(json.dumps(dict(status='CPU_PLAN_ONLY',GPU_launches=0,variants=6,
            target_arithmetic=dict(FADD2=64,FMUL=1,FADD=1),preserves_first_row_sum=True,
            keeps_all_wait_stall_yield_and_other_bytes=True),indent=2));return
    source,parents,provenance=artifacts(a.artifacts)
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    original=Path(parents['native']['cubin']).read_bytes()
    original_sass=subprocess.check_output([a.cuobjdump,'--dump-sass',parents['native']['cubin']],text=True)
    functions=parse_sections(original_sass);name=source['loaded_function'];xs=functions[name]
    checked=audit(xs);write_json(a.out_dir/'rowsum_dfa.json',checked)
    targets={x['pc'] for x in checked['selected']};assert len(targets)==66
    donor=next(x for x in xs if x['asm']=='NOP' and controls(x)['rdbar']==controls(x)['wrbar']==7 and controls(x)['wait_mask']==0)
    assert (donor['lo']>>12)&15==7
    native_words=encode(xs);assert original.count(native_words)==1;offset=original.index(native_words)
    resources=subprocess.check_output([a.cuobjdump,'--dump-resource-usage',parents['native']['cubin']])
    result=dict(status='PREPARING_CPU_ONLY',GPU_launches=0,source_guard_provenance=provenance,
        source_artifacts=str(a.artifacts.resolve()),source_patch_manifest_sha256=provenance['patch_manifest_sha256'],
        full_original_cubin_sha256=sha(original),loaded_function=name,original_full_function_sha256=sha(native_words),
        patcher_sha256=sha(Path(__file__).read_bytes()),dfa_sha256=sha((a.out_dir/'rowsum_dfa.json').read_bytes()),variants=[])
    write_json(a.out_dir/'manifest.json',result)
    for policy in ('native','skip','execute'):
        parent=Path(parents[policy]['cubin']).read_bytes()
        before=parse_sections(subprocess.check_output([a.cuobjdump,'--dump-sass',parents[policy]['cubin']],text=True))
        assert before.keys()==functions.keys() and len(before[name])==len(xs)
        for mode in ('keep','freeze'):
            expect={n:[dict(x) for x in body] for n,body in before.items()};changes=[]
            for x in xs if mode=='freeze' else []:
                if x['pc'] not in targets:continue
                y=expect[name][x['pc']//16];assert y==x
                y.update(lo=donor['lo'],hi=(donor['hi']&~CTRL_MASK)|(x['hi']&CTRL_MASK),asm='NOP')
                assert controls(y)==controls(x) and controls(y)['rdbar']==controls(y)['wrbar']==7
                changes.append(dict(pc=x['pc'],before=x,after=dict(y)))
            assert len(changes)==(66 if mode=='freeze' else 0)
            selected_words=encode(expect[name]);modified=parent[:offset]+selected_words+parent[offset+len(selected_words):]
            changed=[i for i,(x,y) in enumerate(zip(parent,modified)) if x!=y]
            assert len(modified)==len(parent)
            assert all((i-offset)//16*16 in targets for i in changed)
            changed_instructions={((i-offset)//16)*16 for i in changed}
            assert changed_instructions==(targets if mode=='freeze' else set())
            arm=f'rowsum_{mode}_o_{policy}';file=a.out_dir/(arm+'.cubin');file.write_bytes(modified)
            text=subprocess.check_output([a.cuobjdump,'--dump-sass',str(file)],text=True)
            (a.out_dir/(arm+'.sass')).write_text(text)
            actual=parse_sections(text);assert actual==expect
            assert subprocess.check_output([a.cuobjdump,'--dump-resource-usage',str(file)])==resources
            counts=Counter(opcode(x) for x in actual[name]);basecounts=Counter(opcode(x) for x in before[name])
            delta={op:counts[op]-basecounts[op] for op in set(counts)|set(basecounts) if counts[op]!=basecounts[op]}
            assert delta==({'FADD2':-64,'FMUL':-1,'FADD':-1,'NOP':66} if mode=='freeze' else {})
            result['variants'].append(dict(arm=arm,sum_mode=mode,policy=policy,cubin=str(file.resolve()),sha256=sha(modified),
                source_policy_cubin_sha256=sha(parent),changed_from_policy_parent_bytes=changed,changes=changes,
                full_function_sha256={n:sha(encode(body)) for n,body in actual.items()},resources_identical=True,
                unchanged_non_rowsum_instructions=True,unchanged_control_fields=True,guard_bytes_identical_to_policy_parent=True,
                opcode_delta=delta,static_UTCQMMA_count=counts['UTCQMMA'],static_LDTM_count=sum(v for k,v in counts.items() if k.startswith('LDTM')),
                interpretation='keep is byte-identical O-policy parent; freeze deliberately changes only final normalization math by retaining first-KV row_sum'))
            write_json(a.out_dir/'manifest.json',result)
    result['status']='CPU_EXACT_ROWSUM_MATRIX_PASS_RUNTIME_PENDING';write_json(a.out_dir/'manifest.json',result)
    print(json.dumps(dict(status=result['status'],variants=len(result['variants']),GPU_launches=0),indent=2))


if __name__=='__main__':main()
