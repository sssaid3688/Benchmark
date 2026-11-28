"""Result-consumer/branch controls for the apparently one-cycle clock result."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;nv='/usr/local/cuda-13.0/bin/';sha=lambda b:hashlib.sha256(b).hexdigest()
pattern=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pattern,s)]
encode=lambda xs:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
src=p/'ready_gate_source';raw=src.read_bytes();xs=parse((p/(src.name+'.sass')).read_text());code=encode(xs)
assert raw.count(code)==1 and all(x['pc']==i*16 for i,x in enumerate(xs))
k=next(i for i,x in enumerate(xs) if x['asm'].startswith('SYNCS.PHASECHK'))
assert [x['pc'] for x in xs[k-2:k+4]]==[0x270,0x280,0x290,0x2a0,0x2b0,0x2c0]
start,setup,check,sleep,sel,end=xs[k-2:k+4]
assert start['asm']=='CS2R R6, SR_CLOCKLO' and setup['asm']=='SHF.L.U32 R2, R12, 0x1f, RZ'
assert check['asm']=='SYNCS.PHASECHK.TRANS64 P0, [UR4+0x2bc20], R2'
assert sleep['asm']=='NANOSLEEP RZ' and sel['asm']=='SEL R17, RZ, 0x1, !P0'
assert end['asm']=='CS2R R8, SR_CLOCKLO'
assert ((check['hi']>>46)&7)==0 and ((check['hi']>>41)&15)==1
assert ((sel['hi']>>52)&63)==1 and ((sel['hi']>>41)&15)==2
assert not any(re.search(r'\bR(?:6|7)\b',x['asm']) for x in [setup,check,sleep,sel])
elf=(p/(src.name+'.elf')).read_text();name=(p/(src.name+'.sass')).read_text().split('Function : ')[1].splitlines()[0].strip()
reloc=[line for line in elf.splitlines() if line.split() and line.split()[-1]=='.rela.text.'+name]
assert len(reloc)==1 and reloc[0].split()[2]=='0'
meta=re.search(r'\n\.nv\.info\.'+re.escape(name)+r'\n(.*?)(?=\n\.[^\n]|\Z)',elf,re.S);assert meta
offsets=[]
for attr in meta[1].split('Attribute:')[1:]:
    attr_name=attr.splitlines()[0]
    if 'INSTR_OFFSETS' in attr_name:
        value=attr.split('Value:',1)[1].split('\n\t<',1)[0]
        pattern2=r'^\s*0x([0-9a-f]+)\s*:' if 'MBARRIER' in attr_name else r'0x([0-9a-f]+)'
        offsets.extend(int(v,16) for v in re.findall(pattern2,value,re.M))
moving={0x270,0x280,0x2a0,0x2b0};assert not moving.intersection(offsets),(moving,offsets)
for x in xs:
    if re.search(r'\b(BRA|BSSY|CALL)\b',x['asm']):
        touched=moving.intersection(int(v,16) for v in re.findall(r'0x([0-9a-f]+)',x['asm']))
        # The existing loop returns to the beginning of the two-instruction
        # setup/clock region; its entry and both instructions are preserved.
        # A branch to the interior of either reordered region is forbidden.
        if touched:assert touched=={0x270} and x['asm']=='@P0 BRA 0x270'
native=parse((p/'ldred32.sass').read_text());examples=0
for x in native:
    m=re.match(r'BRA.U (!?)UP(\d), 0x([0-9a-f]+)',x['asm'])
    if not m:continue
    delta=int(m[3],16)-x['pc']-16
    if delta<0:continue
    pred=int(m[2])+(8 if m[1] else 0)
    assert x['lo']==0x100007547|((delta&1023)<<14)|((delta>>10)<<34)|(pred<<24)
    assert (x['hi']&0xffffffff)==0x0b800000;examples+=1
assert examples>=10
resource=(p/(src.name+'.resources')).read_text();assert 'STACK:0' in resource and 'LOCAL:0' in resource
assert '.entry' not in (p/(src.name+'.ptx')).read_text()
base=[dict(x) for x in xs]
base[k-2],base[k-1]=dict(setup),dict(start)
base[k]['hi']|=256
base[k+1]=dict(sel)
base[k+2]=dict(sleep)
base[k+2]['hi']=(sleep['hi']&0xffffffff00000000)|0x0b800000
base[k+2]['hi']=(base[k+2]['hi']&~(15<<41))|(1<<41)
at=raw.index(code);variants=[];generated={}
for gap,bypass in [(g,False) for g in [1,3,7]]+[(1,True)]:
    for taken in [False,True]:
        ys=[dict(x) for x in base]
        ys[k-1]['hi']=(ys[k-1]['hi']&~(15<<41))|(gap<<41)
        # The destination is the immediately following clock instruction.
        ys[k+2]['lo']=0x100007547|((7 if taken else 15)<<24)
        if bypass:
            # Explicit target-chain bypass: PHASECHK->NOP; consumer !P0->!PT.
            # Clear the removed producer's write tag and its consumer wait bit.
            ys[k]['lo']=0x7918;ys[k]['hi']=0x000fe20000000000
            assert ((ys[k+1]['hi']>>23)&15)==8
            ys[k+1]['hi']=(ys[k+1]['hi']&~(15<<23))|(15<<23)
            ys[k+1]['hi']&=~(1<<52)
        arm=f'g{gap}_'+('bypass_' if bypass else 'check_')+('taken' if taken else 'fallthrough')
        dest=p/('ready_gate_'+arm);assert not dest.exists()
        new=raw[:at]+encode(ys)+raw[at+len(code):];dest.write_bytes(new);dest.chmod(src.stat().st_mode)
        dis=subprocess.check_output([nv+'cuobjdump','--dump-sass',str(dest)],text=True);(p/(dest.name+'.sass')).write_text(dis)
        got=parse(dis);assert encode(got)==encode(ys)
        assert got[k+2]['asm']==f'BRA.U {"UPT" if taken else "!UPT"}, 0x2c0'
        assert got[k-1]['asm']==start['asm'] and got[k-2]['asm']==setup['asm']
        assert not any('NANOSLEEP' in x['asm'] for x in got)
        if bypass:
            assert got[k]['asm']=='NOP' and got[k+1]['asm']=='SEL R17, RZ, 0x1, !PT'
        else:assert got[k]['asm'].startswith('SYNCS.PHASECHK.TRANS64.TRYWAIT')
        assert subprocess.check_output([nv+'cuobjdump','--dump-resource-usage',str(dest)],text=True)==resource
        assert '.entry' not in subprocess.check_output([nv+'cuobjdump','--dump-ptx',str(dest)],text=True)
        generated[gap,bypass,taken]=new
        variants.append(dict(arm=arm,gap=gap,bypass=bypass,taken=taken,file=dest.name,sha256=sha(new)))
    aa,bb=generated[gap,bypass,False],generated[gap,bypass,True]
    differences=[i for i,(a,b) in enumerate(zip(aa,bb)) if a!=b]
    assert differences==[at+0x2b0+3] and aa[differences[0]]^bb[differences[0]]==8
frozen=json.loads((p/'ready_single_training_frozen.json').read_text());assert frozen['candidate_result_cycles']==1
plan=dict(status='STATIC PASS; prospective branch/bypass validation before new GPU launches',
          variants=variants,source_sha256=sha(raw),resource_usage=resource,
          common_changes='Move start after phase setup; TEST->TRY; move original SEL before branch; replace NANOSLEEP with BRA.U to next clock; branch delay1',
          only_branch_pair_change='one bit27 in lower64word switches UPT and !UPT; identical target and all other bytes',
          bypass='Explicit diagnostic removes PHASECHK and its output dependency; not a single-mode ablation. Only ready-state is valid for bypass.',
          protected_runtime_offsets=offsets,text_relocations_empty=True,branch_encoding_native_examples=examples,
          loop_entry='Existing @P0 BRA0x270 enters reordered SHF then CS2R; both run each iteration, no entry into interior',
          warmups=10,samples=10,forward_order=[v['arm'] for v in variants],reverse_order=[v['arm'] for v in reversed(variants)],
          prediction_from_prior_candidate=dict(L=1,fallthrough='gap+L+2+1',taken='gap+L+2+10',
                                                bypass_fallthrough=5,bypass_taken=14,
                                                median_tolerance_cycles=1,minimum_tolerance_cycles=1),
          heldout='all single-warp32/128window forward/reverse cases; no refitting of prior L1; retain multiwarp diagnostics',
          interpretation='If target and bypass do not agree as L1 predicts, reject simple one-cycle identification. A new latency is not automatically accepted by subtracting without control-transfer checks.',
          full_FA_timing_used=False,no_PTX_fallback=True,SourceCounters=False,globaltimer=False)
(p/'ready_gate_plan.json').write_text(json.dumps(plan,indent=2)+'\n')
print('READY_GATE_STATIC_PASS',len(variants),'INSTRUCTIONS',len(xs),'METADATA',offsets,flush=True)
