"""Check uniform mode values on every reachable direct-control-flow path."""
from pathlib import Path
import json,re,sys
H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P))
from prepare import sha,save
from prepare_recompiled_corr_policy import parse_sections
from prepare_lp_correction_patch import canonical
m=json.loads((H/'artifacts_v1/manifest.json').read_text())
d=H/'compile8193_v1/worker'
assert sha(d/'compiled.cubin')==m['parent_cubin_sha256']
xs=next(iter(parse_sections((d/'compiled.sass').read_text()).values()));by={x['pc']:x for x in xs}
sw=m['switch'];slot=sw['slot']['pc'];use=sw['flag_use']['pc'];branch=sw['load_path']['branch']['pc']
reg=sw['register'];up=canonical(by[use]['asm']).split()[1].rstrip(',')
todo=[(slot,False,False)];seen=set();kills=set();uses=set();exits=set()
while todo:
    pc,live_reg,live_up=todo.pop()
    if (pc,live_reg,live_up) in seen:continue
    seen.add((pc,live_reg,live_up));x=by[pc];a=canonical(x['asm'])
    pred=''
    if a.startswith('@'):pred,a=a.split(' ',1)
    op=a.split()[0];ops=a[len(op):].strip();parts=[t.strip() for t in ops.split(',')]
    rr=bool(re.search(r'\b'+reg+r'\b',a));pr=bool(re.search(r'\b'+up+r'\b',a))
    if pc==slot:
        assert not pred and parts[0]==reg
        live_reg=True
    elif rr and live_reg:
        if pc==use:
            assert not pred and parts[:3]==[up,'URZ',reg]
            live_up=True;uses.add(pc)
        elif parts[0]==reg:
            assert not pred and len(re.findall(r'\b'+reg+r'\b',a))==1
            live_reg=False;kills.add((pc,reg))
        else:raise AssertionError(('unexpected_live_mode_use',hex(pc),a))
    if pr and live_up and pc!=use:
        if pc==branch:uses.add(pc)
        elif parts[0]==up and op=='UPLOP3.LUT':
            assert not pred and len(re.findall(r'\b'+up+r'\b',a))==1
            live_up=False;kills.add((pc,up))
        else:raise AssertionError(('unexpected_live_predicate_use',hex(pc),a))
    if op.startswith('BRA'):
        hit=re.fullmatch(r'(?:(!?UP[0-6]), )?(0x[0-9a-f]+)',ops);assert hit,(hex(pc),a)
        successors=[int(hit[2],16)]
        if pred or hit[1]:successors.append(pc+16)
    elif op=='EXIT':
        exits.add(pc);successors=[pc+16] if pred else []
    else:
        assert not op.startswith(('BRX','JMP','CALL','RET','BSSY','BSYNC')), (hex(pc),a)
        successors=[pc+16]
    todo.extend((p,live_reg,live_up) for p in successors)
assert uses=={use,branch} and exits and (0xb790,up) in kills
save(H/'mode_flow.json',dict(status='PASS_UNIFORM_MODE_CONTROL_FLOW',auditor_sha256=sha(__file__),
    parent_cubin_sha256=m['parent_cubin_sha256'],patch_manifest_sha256=sha(H/'artifacts_v1/manifest.json'),
    visited_states=len(seen),mode_value_uses=sorted(uses),redefinitions=sorted(kills),exits=sorted(exits),
    scope='Conservative direct CFG from the patched uniform-mode definition, all conditional paths. Mode data reaches only the score-load branch; the predicate is redefined before reuse. Does not model dynamic instruction stalls or prove warp scheduling.'))
print(json.dumps(dict(status='PASS_UNIFORM_MODE_CONTROL_FLOW',visited_states=len(seen),uses=[hex(x) for x in sorted(uses)],kills=sorted(kills))))
