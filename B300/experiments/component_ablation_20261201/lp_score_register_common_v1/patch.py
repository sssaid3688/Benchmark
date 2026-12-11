"""One uniform mode immediate plus the two exact O predicates; CPU only."""
import json,re,subprocess,sys
from collections import Counter
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P))
from prepare import sha,save,validate
from prepare_recompiled_corr_policy import parse_sections,encode,opcode,controls
from prepare_lp_correction_patch import canonical
CTRL_MASK=((1<<18)-1)<<41
def guards(xs):
    by={x['pc']:x for x in xs};out=[]
    for i,g in enumerate(xs):
        m=re.fullmatch(r'@!(P[0-6]) BRA (0x[0-9a-f]+)',canonical(g['asm']))
        if not m:continue
        pred=m[1];target=int(m[2],16);body=[x for x in xs if g['pc']<x['pc']<target];c=Counter(opcode(x) for x in body)
        if c.get('LDTM.x16')!=8 or c.get('FMUL2')!=64 or c.get('STTM.x16')!=8:continue
        assert c==Counter({'R2UR':2,'LDTM.x16':8,'FMUL2':64,'STTM.x16':8,'FENCE.VIEW.ASYNC.T':1})
        nz=canonical(xs[i-1]['asm']);nm=re.fullmatch(r'ISETP.NE.U32.AND '+pred+r', PT, (R\d+), RZ, PT',nz);assert nm
        vr=nm[1];prefix=xs[i-12:i]
        votes=[x for x in prefix if re.fullmatch(r'VOTE.ANY '+vr+r', PT, !P[0-6]',canonical(x['asm']))];assert len(votes)==1
        vp=canonical(votes[0]['asm']).split('!')[-1]
        comps=[x for x in prefix if re.fullmatch(r'FSETP.GEU.AND '+vp+r', PT, R\d+, 1, PT',canonical(x['asm']))];assert len(comps)==1
        scale=canonical(comps[0]['asm']).split(', ')[2]
        loads=[x for x in prefix if canonical(x['asm']).startswith('LDTM '+scale+', tmem[')];assert len(loads)==1
        bars=[x for x in prefix if opcode(x).startswith('BAR.SYNC') and x['pc']<loads[0]['pc']];assert len(bars)==1
        assert bars[0]['pc']<loads[0]['pc']<comps[0]['pc']<votes[0]['pc']<xs[i-1]['pc']<g['pc']
        assert not any(opcode(x).startswith(('BRA','CALL','RET')) for x in xs if bars[0]['pc']<=x['pc']<g['pc'])
        addr=[]
        for x in body[:2]:
            mm=re.fullmatch(r'R2UR (UR\d+), (R\d+)',canonical(x['asm']));assert mm;addr.append(mm.groups())
        assert addr[0][1]==addr[1][1]
        offsets=[]
        for j in range(8):
            chunk=body[2+j*10:2+(j+1)*10]
            mm=re.fullmatch(r'LDTM.x16 R(\d+), tmem\['+addr[0][0]+r'\+(0x[0-9a-f]+)\]',canonical(chunk[0]['asm']));assert mm
            reg=int(mm[1]);off=int(mm[2],16);offsets.append(off)
            for k,x in enumerate(chunk[1:9]):assert canonical(x['asm'])==f'FMUL2 R{reg+2*k}, R{reg+2*k}.F32x2.HI_LO, {scale}.F32'
            assert canonical(chunk[-1]['asm']) in [f'STTM.x16 tmem[{a[0]}+0x{off:x}], R{reg}' for a in addr]
        assert offsets in ([0x100+j*16 for j in range(8)],[0x180+j*16 for j in range(8)])
        stage=0 if offsets[0]==0x100 else 1
        assert canonical(by[target]['asm'])==f'SYNCS.ARRIVE.TRANS64.A1T0 RZ, [UR41+0x{0x80+8*stage:x}], RZ'
        assert (g['lo']>>12)&15==8+int(pred[1:]) and controls(g)['wrbar']==controls(g)['rdbar']==7
        out.append(dict(stage=stage,guard_pc=g['pc'],target_pc=target,guard=g,body_counts=dict(c),handshake=bars[0],scale_load=loads[0],compare=comps[0],vote=votes[0],nonzero=xs[i-1],release=by[target]))
    assert len(out)==2 and [x['stage'] for x in out]==[0,1] and sum(opcode(x)=='VOTE.ANY' for x in xs)==2
    return out
def locate(xs):
    switch=[x for x in xs if 'SMID' in x['asm']];assert len(switch)==1
    x=switch[0];m=re.fullmatch(r'S2UR (UR\d+), SR_VIRTUALSMID',canonical(x['asm']));assert m
    reg=m[1];users=[y for y in xs if x['pc']<y['pc']<0xb750 and re.search(r'\b'+reg+r'\b',canonical(y['asm']))]
    assert len(users)==1 and re.fullmatch(r'ULOP3.LUT (UP[0-6]), URZ, '+reg+r', 0x1, URZ, 0xc0, !UPT',canonical(users[0]['asm'])),users
    predicate=canonical(users[0]['asm']).split()[1].rstrip(',')
    candidates=[]
    for y in xs:
        m=re.fullmatch(r'BRA.U '+predicate+r', (0x[0-9a-f]+)',canonical(y['asm']))
        if not m or y['pc']<users[0]['pc']:continue
        end=int(m[1],16);body=[z for z in xs if y['pc']<z['pc']<end];c=Counter(opcode(z) for z in body)
        if c['LDTM.x32']==4:
            assert c==Counter({'R2UR':4,'LDTM.x32':4,'IMAD.MOV.U32':28,'MOV':26}),c
            candidates.append(dict(branch=y,target=end,counts=dict(c),instructions=body))
    assert len(candidates)==1
    return dict(slot=x,register=reg,flag_use=users[0],load_path=candidates[0])
if __name__=='__main__':
    validate(H/'overlay_v1');d=H/'compile8193_v1/worker';r=json.loads((d/'result.json').read_text());assert r['finite'] and r['no_spill']
    assert sha(d/'compiled.cubin')==r['cubin_sha256'] and r['source_manifest_sha256']==sha(H/'overlay_v1/manifest.json')
    raw=(d/'compiled.cubin').read_bytes();fs=parse_sections((d/'compiled.sass').read_text());assert len(fs)==1;fn,xs=next(iter(fs.items()));words=encode(xs);assert raw.count(words)==1
    sw=locate(xs);og=guards(xs);base=raw.index(words);out=H/'artifacts_v1';assert not out.exists();out.mkdir()
    donor=next(x for x in xs if re.fullmatch(r'UMOV UR\d+, 0x1',canonical(x['asm'])) and controls(x)['wrbar']==controls(x)['rdbar']==7)
    variants=[]
    for arm,imm in [('reload',0),('resident',1)]:
        for policy,nibble in [('native',None),('skip',7),('execute',15)]:
            patched=bytearray(raw);y=dict(sw['slot']);reg=int(sw['register'][2:])
            y['lo']=(donor['lo']&~((0xffffffff<<32)|(255<<16)))|(imm<<32)|(reg<<16)
            y['hi']=(donor['hi']&~CTRL_MASK)|(sw['slot']['hi']&CTRL_MASK);y['hi']=(y['hi']&~(7<<46))|(7<<46)
            expected=[dict(x) for x in xs];expected[y['pc']//16]=y
            patched[base+y['pc']:base+y['pc']+16]=encode([y])
            target_slots={y['pc']}
            for g in og if nibble is not None else []:
                z=expected[g['guard_pc']//16];z['lo']=(z['lo']&~(15<<12))|(nibble<<12)
                patched[base+z['pc']:base+z['pc']+16]=encode([z]);target_slots.add(z['pc'])
            cp=out/f'{arm}_{policy}.cubin';cp.write_bytes(patched)
            ss=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(cp)],text=True);(out/f'{arm}_{policy}.sass').write_text(ss)
            actual=parse_sections(ss)[fn];assert encode(actual)==encode(expected)
            assert canonical(actual[y['pc']//16]['asm'])==f'UMOV {sw["register"]}, 0x{imm:x}'
            assert controls(actual[y['pc']//16])==dict(controls(sw['slot']),wrbar=7)
            for g in og if nibble is not None else []:assert canonical(actual[g['guard_pc']//16]['asm'])==('' if policy=='skip' else '@!PT ')+f'BRA 0x{g["target_pc"]:x}'
            assert subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-resource-usage',str(cp)],text=True)==r['resources']
            delta=[i for i,(a,b) in enumerate(zip(raw,patched)) if a!=b];assert all((i-base)//16*16 in target_slots for i in delta)
            assert all(encode([a])==encode([b]) for a,b in zip(xs,actual) if a['pc'] not in target_slots)
            variants.append(dict(arm=arm,policy=policy,file=cp.name,sha256=sha(cp),changed_bytes=delta,slots=sorted(target_slots),function_sha256=__import__('hashlib').sha256(encode(actual)).hexdigest()))
    for policy in ('native','skip','execute'):
        a,b=[(out/f'{arm}_{policy}.cubin').read_bytes() for arm in ('reload','resident')]
        assert [i for i,(x,y) in enumerate(zip(a,b)) if x!=y]==[base+sw['slot']['pc']+4]
    save(out/'manifest.json',dict(status='PASS_COMMON_MODE_AND_O_PATCHES_CPU',builder_sha256=sha(__file__),source_manifest_sha256=sha(H/'overlay_v1/manifest.json'),parent_cubin_sha256=sha(d/'compiled.cubin'),
        switch=sw,guards=og,variants=variants,mode_pair_changed_bytes=1,resources=r['resources'],
        interpretation='Same entire function for both modes except one immediate byte. Resident skips exactly four LDTM.x32, four address R2UR and 54 register-routing moves. All ADD/pack and synchronization execute outside this block. Not an isolated four-instruction latency measurement.'))
    print(json.dumps(dict(status='PASS_COMMON_MODE_AND_O_PATCHES_CPU',variants=6,switch=sw['slot'],load_path_counts=sw['load_path']['counts'])))
