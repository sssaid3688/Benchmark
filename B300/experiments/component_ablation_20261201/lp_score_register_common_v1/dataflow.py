"""Hash-bound initialization, carry, ADD/pack/store and slow-wait proof."""
from collections import Counter
from itertools import product
from pathlib import Path
import copy,json,re,sys
H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P));sys.path.insert(0,str(P/'lp_timeline_rowsum_cpu_v1'))
from prepare import sha,save,validate
from patch import locate,guards
from prepare_recompiled_corr_policy import parse_sections,opcode,encode
from prepare_lp_correction_patch import canonical
from audit_probe_rowsum import effects,unpack
validate(H/'overlay_v1');m=json.loads((H/'artifacts_v1/manifest.json').read_text());d=H/'compile8193_v1/worker'
assert sha(d/'compiled.cubin')==m['parent_cubin_sha256'];xs=next(iter(parse_sections((d/'compiled.sass').read_text()).values()));by={x['pc']:x for x in xs}
assert locate(xs)==m['switch'] and guards(xs)==m['guards']
loops=[]
for x in xs:
    mm=re.fullmatch(r'BRA.U UP[0-6], (0x[0-9a-f]+)',canonical(x['asm']))
    if not mm:continue
    start=int(mm[1],16);r=[z for z in xs if start<=z['pc']<=x['pc']];c=Counter(opcode(z) for z in r)
    if start<x['pc'] and x['pc']-start<0x3000 and c['FADD']==128 and c['F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C']==64:loops.append((start,x['pc'],r))
assert len(loops)==1;lo,hi,region=loops[0]
loadpcs={x['pc'] for x in m['switch']['load_path']['instructions'] if opcode(x)=='LDTM.x32'}
skiplo=m['switch']['load_path']['branch']['pc'];skiphi=m['switch']['load_path']['target']
waits={}
for x in region:
    mm=re.fullmatch(r'@!P[0-6] BRA (0x[0-9a-f]+)',canonical(x['asm']))
    if mm:
        target=int(mm[1],16);assert target>hi;body=[];pc=target
        while True:
            y=by[pc];body.append(y)
            if canonical(y['asm'])==f'BRA 0x{x["pc"]+16:x}':break
            assert len(body)<16;pc+=16
        assert len(body)==6 and sum(opcode(y)=='BRA' for y in body)==2
        waits[x['pc']]=body
assert len(waits)==2
def reg(x):return int(x.removesuffix('.reuse')[1:])
def simple(x,state,strict=False):
    pred,op,parts=unpack(x);read,written=effects(x);floating={r:state[r] for r in read if state.get(r,{}).get('kind')=='float'}
    cp=None
    if op=='MOV' and re.fullmatch(r'R\d+',parts[1]):cp=state.get(reg(parts[1]))
    if op=='IMAD.MOV.U32' and parts[1:3]==['RZ','RZ'] and re.fullmatch(r'R\d+',parts[3]):cp=state.get(reg(parts[3]))
    if strict and floating:assert cp is not None,dict(pc=hex(x['pc']),asm=x['asm'],unexpected_float_consumers=floating)
    assert not pred or not written,dict(pc=hex(x['pc']),asm=x['asm'])
    for r in written:state.pop(r,None)
    if cp is not None:
        assert len(written)==1;state[next(iter(written))]=cp
def pack(x,state,epoch,converted=None):
    pred,op,parts=unpack(x);assert not pred;values=[]
    for p in parts[1:3]:
        v=state[reg(p)];assert v['kind']=='float' and v['epoch']==epoch,(x,v);values+=v['tokens']
        if converted is not None:converted+=v['tokens']
    if parts[3]!='RZ':
        v=state[reg(parts[3])];assert v['kind']=='pack' and v['epoch']==epoch and len(v['tokens'])==2,(x,v);values+=v['tokens']
    state[reg(parts[0])]=dict(kind='pack',epoch=epoch,tokens=values)
def side(body,state):
    for y in body:simple(y,state,strict=True)
    once=copy.deepcopy(state)
    for y in body:simple(y,state,strict=True)
    assert state==once
# Every persistent work tile executes a real first load + masked softmax.
# Each EX2 produces one initialized score; track pure copies to loop entry.
init={};tokens=0;first=next(x['pc'] for x in xs if opcode(x)=='MUFU.EX2')
for x in xs:
    if not first<=x['pc']<lo:continue
    pred,op,parts=unpack(x)
    if op=='MUFU.EX2':
        assert not pred;init[reg(parts[0])]=dict(kind='float',epoch=0,tokens=[tokens]);tokens+=1
    elif op=='F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C':pack(x,init,0)
    else:simple(x,init)
assert tokens==128
def run(entry,mode,epoch,choices):
    state=copy.deepcopy(entry);loaded=[];added=[];converted=[];stored=[];sources=[]
    for x in region:
        if mode=='resident' and skiplo<x['pc']<skiphi:continue
        pc=x['pc'];pred,op,parts=unpack(x)
        if op=='LDTM.x32':
            assert mode=='reload' and not pred and pc in loadpcs
            start=reg(parts[0]);base=len(loaded)
            for j in range(32):state[start+j]=dict(kind='float',epoch=epoch,tokens=[base+j]);loaded.append(base+j)
        elif op=='FADD':
            assert not pred and parts[-1]=='1';v=state.get(reg(parts[1]));assert v and v['kind']=='float' and v['epoch']==epoch,(hex(pc),parts,v)
            token,=v['tokens'];added.append(token);sources.append(dict(pc=pc,source=reg(parts[1]),token=token))
            state[reg(parts[0])]=dict(kind='float',epoch=epoch+1,tokens=[token])
        elif op=='F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C':pack(x,state,epoch+1,converted)
        elif op=='STTM.x8':
            assert not pred;start=reg(parts[1])
            for j in range(8):
                v=state[start+j];assert v['kind']=='pack' and v['epoch']==epoch+1 and len(v['tokens'])==4,(x,v);stored+=v['tokens']
        else:simple(x,state,strict=True)
        if pc in waits and choices[list(waits).index(pc)]:side(waits[pc],state)
    assert Counter(added)==Counter(converted)==Counter(stored)==Counter(range(128))
    assert len(loaded)==(128 if mode=='reload' else 0)
    return state,dict(mode=mode,epoch=epoch,wait_choices=choices,loads=len(loaded),adds=len(added),converted=len(converted),stored=len(stored),sources=sources)
proofs=[];resident_mapping=None
for mode in ('reload','resident'):
    for first_waits in product((False,True),repeat=2):
        state,p0=run(init,mode,0,first_waits)
        for next_waits in product((False,True),repeat=2):
            end,p1=run(state,mode,1,next_waits)
            if mode=='resident':
                mapping=[(x['source'],x['token']) for x in p0['sources']]
                assert mapping==[(x['source'],x['token']) for x in p1['sources']]
                if resident_mapping is None:resident_mapping=mapping
                assert resident_mapping==mapping
                # A stable register->token layout plus preserved update gives induction.
                for r,t in mapping:assert end[r]==dict(kind='float',epoch=2,tokens=[t])
            proofs.append(dict(mode=mode,first_waits=first_waits,next_waits=next_waits,counts_first={k:p0[k] for k in ('loads','adds','converted','stored')},counts_next={k:p1[k] for k in ('loads','adds','converted','stored')}))
counts=Counter(opcode(x) for x in xs);assert counts['UTCQMMA']==48 and counts['UTCCP.T.S.4x32dp128bit']==24 and not any(k.startswith(('LDL','STL')) for k in counts)
save(H/'dataflow.json',dict(status='PASS_SCORE_REGISTER_DATAFLOW',auditor_sha256=sha(__file__),parent_cubin_sha256=m['parent_cubin_sha256'],source_manifest_sha256=m['source_manifest_sha256'],patch_manifest_sha256=sha(H/'artifacts_v1/manifest.json'),
    preserved_non_target_work=True,no_spill=True,loop_begin=lo,loop_end=hi,initial_exp_values=128,resident_register_token_mapping=resident_mapping,wait_paths=proofs,load_path=m['switch']['load_path'],
    invariant='Resident first values originate from 128 real first-tile EX2 outputs; each step updates every token once, packs/stores every token once and retains the same register-token layout for the next iteration. Both slow waits or bypasses cannot consume/overwrite live score values. Reload replaces all 128 values through 4 real loads before the same ADD/pack.',
    limitation='The skipped score-load path also has four address R2UR and 54 routing moves. It is not an isolated four-LDTM latency. All other machine bytes are shared, and dynamic MMA/TMEM counters remain required.'))
print(json.dumps(dict(status='PASS_SCORE_REGISTER_DATAFLOW',loop=[hex(lo),hex(hi)],paths=len(proofs),resident_values=len(resident_mapping))))
