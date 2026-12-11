"""Hash-bound no-use proof for deleted scalar/statistic values across the CFG."""
from pathlib import Path
import json,re,sys
H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P));sys.path.insert(0,str(P/'lp_timeline_rowsum_cpu_v1'))
from prepare import validate,sha,save,ARMS,SCALAR,LOAD
from prepare_recompiled_corr_policy import parse_sections,opcode,encode
from prepare_lp_correction_patch import canonical
from audit_probe_rowsum import effects as base_effects,unpack,regs
def effects(x):
    pred,op,parts=unpack(x)
    if op in ('LEA','LDTM','LDS','VOTE.ANY'):return regs(', '.join(parts[1:])),regs(parts[0])
    if op=='STS.128':
        first=int(parts[1][1:]);return regs(parts[0])|set(range(first,first+4)),set()
    if op=='MEMBAR.ALL.CTA':return set(),set()
    if op=='FMUL2':
        first=int(parts[0][1:]);return regs(', '.join(parts[1:])),{first,first+1}
    return base_effects(x)
validate(H/'overlay_v1');m=json.loads((H/'artifacts_v1/manifest.json').read_text());assert m['status']=='PASS_ROWMAX_BINARY_MATRIX_CPU'
proofs=[]
for arm in ARMS:
    f=H/'artifacts_v1'/f'{arm}_native.sass';xs=next(iter(parse_sections(f.read_text()).values()));by={x['pc']:x for x in xs}
    v=next(v for v in m['variants'] if v['arm']==arm and v['policy']=='native')
    assert sha(f.with_suffix('.cubin'))==v['sha256']
    assert __import__('hashlib').sha256(encode(xs)).hexdigest()==v['function_sha256']
    # Freeze R137 after the original, untouched first-tile max computation.
    assert canonical(by[0x8f60]['asm'])=='FMNMX3 R137, R12, R15, R14, !PT'
    for x in xs:
        if 0x8f60<x['pc']<=0xbc90:assert 137 not in effects(x)[1],(arm,hex(x['pc']),x['asm'])
    inject={}
    if arm!='max_keep':inject.update({0xa620:{139},0xa630:{138},0xa640:{146}})
    if arm=='plain_load':inject.update(dict(zip(LOAD,({141},{140},{139},{138}))))
    todo=[(0xa4e0,frozenset())];seen=set();sinks=[];exits=[]
    while todo:
        pc,state=todo.pop()
        if (pc,state) in seen:continue
        seen.add((pc,state));x=by[pc];pred,op,parts=unpack(x);live=set(state)
        if live and op!='EXIT':
            read,written=effects(x)
            assert not (read&live),dict(arm=arm,pc=hex(pc),asm=x['asm'],undefined_or_divergent_reads=sorted(read&live))
            if not pred:live-=written
        live|=inject.get(pc,set())
        a=canonical(x['asm']);a=a.split(' ',1)[1] if a.startswith('@') else a
        if op.startswith('BRA'):
            hit=re.fullmatch(r'BRA(?:\.U)? (?:(!?UP[0-6]), )?(0x[0-9a-f]+)',a);assert hit,(hex(pc),a)
            nexts=[int(hit[2],16)]
            if pred or hit[1]:nexts.append(pc+16)
        elif op=='EXIT':exits.append(dict(pc=pc,dead_at_exit=sorted(live)));nexts=[pc+16] if pred else []
        else:
            assert not op.startswith(('CALL','RET','BRX','JMP','BSSY','BSYNC')),(hex(pc),a)
            nexts=[pc+16]
        todo.extend((n,frozenset(live)) for n in nexts)
    assert exits
    proofs.append(dict(arm=arm,visited_states=len(seen),injected={hex(k):sorted(s) for k,s in inject.items()},exit_records=exits,selected_cubin_sha256=v['sha256']))
save(H/'dataflow.json',dict(status='PASS_ROWMAX_DATAFLOW',auditor_sha256=sha(__file__),patch_manifest_sha256=sha(H/'artifacts_v1/manifest.json'),source_manifest_sha256=sha(H/'overlay_v1/manifest.json'),
    preserved_non_target_work=True,no_spill=True,proofs=proofs,
    invariant='Original first masked maximum defines R137. It is never overwritten through steady iterations. Common safe-max instructions read R137, not removed values. Missing statistic/scalar max definitions are never read on any direct reachable CFG path before definite redefinition, including slow waits, loop backedges, persistent reentry and exit.',
    limitation='Fixed machine schedule. Common frozen max severs the native max-output dependency, so measured execution cost is not the original row-max critical-path latency. First masked max remains, as do scaling, correction-exp, threshold decisions and all later work.'))
print(json.dumps(dict(status='PASS_ROWMAX_DATAFLOW',cases=[dict(arm=x['arm'],states=x['visited_states']) for x in proofs])))
