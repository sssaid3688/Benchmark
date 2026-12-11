"""Offline independent whole-byte/semantic checks for LP component files."""
from pathlib import Path
import json
from prepare_recompiled_corr_policy import parse_sections,encode,sha,controls,opcode,write_json
from prepare_lp_softmax_components import audit

P=Path(__file__).resolve().parent
D=P/'lp_softmax_components_cpu_v1'
manifest=json.loads((D/'manifest.json').read_text())
rows=[]
for v in manifest['variants']:
    parent=D/f"keep_o_{v['policy']}.cubin"
    path=D/(v['arm']+'.cubin');payload=path.read_bytes();old=parent.read_bytes()
    assert sha(payload)==v['sha256'] and sha(old)==v['source_policy_cubin_sha256']
    parsed=parse_sections(path.with_suffix('.sass').read_text())
    source=parse_sections(parent.with_suffix('.sass').read_text())
    name=manifest['loaded_function'];offset=old.index(encode(source[name]))
    assert parsed.keys()==source.keys()
    changed=[i for i,(a,b) in enumerate(zip(old,payload)) if a!=b]
    assert len(payload)==len(old) and changed==v['changed_from_policy_parent_bytes']
    pcs={((i-offset)//16)*16 for i in changed}
    assert pcs=={x['pc'] for x in v['changes']}
    for fn,body in parsed.items():
        words=encode(body);assert sha(words)==v['full_function_sha256'][fn] and payload.count(words)==1
        for x,y in zip(source[fn],body):
            assert controls(x)==controls(y)
            if fn!=name or x['pc'] not in pcs:assert x==y
    if v['component']=='exp68':
        assert len(pcs)==68
        for pc in pcs:
            x=source[name][pc//16];y=parsed[name][pc//16]
            assert opcode(x)=='MUFU.EX2' and y['asm']=='NOP'
            assert controls(x)['rdbar']==controls(x)['wrbar']==7
            a,b=x['asm'].split(' ',1)[1].split(', ');assert a==b
    elif v['component']=='packzero32':
        assert len(pcs)==64
        assert sum(parsed[name][pc//16]['asm']=='NOP' for pc in pcs)==32
        for pc in pcs:
            x=source[name][pc//16];y=parsed[name][pc//16]
            assert opcode(x).startswith('F2FP.') and controls(x)['rdbar']==controls(x)['wrbar']==7
            assert y['asm']=='NOP' or y['asm'].startswith('MOV R') and y['asm'].endswith(', 0x0')
    else:assert not pcs
    rows.append(dict(arm=v['arm'],payload_sha256=sha(payload),changed_instructions=len(pcs),pass_check=True))
baseline=next(iter(parse_sections((D/'keep_o_native.sass').read_text()).values()))
dfa=audit(baseline)
for value in dfa['propagation'].values():
    assert value['passes'][-1]['tainted_at_backedge']==value['passes'][-2]['tainted_at_backedge']
# MOV-zero definitions precede their STTM consumers by at least four retained
# issue-stall cycles; this is a schedule audit, not a measured MOV latency.
gaps=[]
for group in dfa['pack_store_groups']:
    for pc in group['zero_mov_pcs']:
        cycles=sum(controls(x)['stall'] for x in baseline if pc<=x['pc']<group['store']['pc'])
        assert cycles>=4
        gaps.append(cycles)
result=dict(status='PASS_CPU_INDEPENDENT_COMPONENT_CHECK',GPU_launches=0,
    manifest_sha256=sha((D/'manifest.json').read_bytes()),variants=rows,
    dataflow_status=dfa['status'],loop_taint_fixed_point_verified=True,
    pack_MOV_to_STTM_retained_stall_cycle_min=min(gaps),
    note='No GPU run and no accuracy claim. Runtime smoke/actual loaded identity still required.')
write_json(P/'lp_softmax_components_independent_check.json',result)
print(result['status'],len(rows),min(gaps))
