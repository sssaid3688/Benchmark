"""Same-PC non-clock writer controls; all timestamp instructions remain identical."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest();cuda='/usr/local/cuda-13.0';dump=cuda+'/bin/cuobjdump'
old=json.loads((p/'scheduler_nop_yield_static_audit.json').read_text());v=old['baseline'];src=p/v['filename'];raw=src.read_bytes();assert sha(raw)==v['sha256']
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def parse(s):return [dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
def enc(xs):return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
xs=parse(src.with_suffix('.sass').read_text());assert raw.count(enc(xs))==1
refs=[x for x in xs if re.search(r'\bR71\b',x['asm'])]
assert [x['pc'] for x in refs]==[0x10,0xa0,0xb0,0x1550]
assert refs[-1]['asm']=='STG.E desc[UR4][R2.64+0xc], R71'
# Address and participation are fully computed before the first target. The only
# subsequent R71 use is its existing output store, making the writer observable.
assert all(x['pc']<0x100 for x in refs[:-1])
mov=next(x for x in xs if x['asm']=='IMAD.MOV.U32 R5, RZ, RZ, 0x1')
zero=next(x for x in parse((p/'ldred32.sass').read_text()) if x['asm']=='CS2R R6, SRZ')
assert mov['lo']==0x00000001ff057424 and zero['lo']==0x0000000000067805
assert (zero['hi']&((1<<41)-1))==0x1ff00
templates={
    'cs2rz':dict(lo=(zero['lo']&~(255<<16))|(71<<16),operand_hi=0xff00,asm='CS2R.32 R71, SRZ',marker=0),
    'mov1':dict(lo=(mov['lo']&~(255<<16))|(71<<16),operand_hi=mov['hi']&((1<<41)-1),asm='IMAD.MOV.U32 R71, RZ, RZ, 0x1',marker=1)}
records=[];allxs={};target_pcs=[int(x,16) for x in old['target_Nop_pcs']]
for kind,t in templates.items():
    for y in [1,0]:
        ys=[dict(x) for x in xs]
        for pc in target_pcs:
            x=ys[pc//16];assert x['asm']=='NOP' and (x['hi']>>41)&15==4
            control=(x['hi']&~((1<<41)-1))&~(1<<45);control|=y<<45
            x.update(lo=t['lo'],hi=control|t['operand_hi'],asm=t['asm'])
        data=raw.replace(enc(xs),enc(ys));mode=f'cs1_writer_{kind}_y{y}';dst=p/f'scheduler_clock_trace_{mode}.cubin';assert not dst.exists();dst.write_bytes(data)
        sass=subprocess.check_output([dump,'--dump-sass',str(dst)],text=True);dst.with_suffix('.sass').write_text(sass);assert parse(sass)==ys
        assert subprocess.check_output([dump,'--dump-resource-usage',str(dst)],text=True)==subprocess.check_output([dump,'--dump-resource-usage',str(src)],text=True)
        assert '.entry' not in subprocess.check_output([dump,'--dump-ptx',str(dst)],text=True)
        assert all(a==b for a,b in zip(xs,ys) if a['pc'] not in target_pcs)
        allxs[mode]=(data,ys)
        records.append(dict(mode=mode,kind=kind,raw_yield=y,filename=dst.name,sha256=sha(data),expected_marker=t['marker']))
    aa,xx=allxs[f'cs1_writer_{kind}_y1'];bb,yy=allxs[f'cs1_writer_{kind}_y0']
    assert sum(a!=b for a,b in zip(aa,bb))==32
    changes=[(a,b) for a,b in zip(xx,yy) if a!=b];assert len(changes)==32
    assert all(a['asm']==b['asm']==t['asm'] and a['lo']==b['lo'] and a['hi']^b['hi']==1<<45 for a,b in changes)
# Host-only checker change; the kernel is always loaded from the explicit cubin.
source=(p/'scheduler_clock_trace_driver.cpp').read_text()
assert 'if(argc!=3)return 2;' in source and 'if(sm!=firstsm||active!=expected||tid!=unsigned(t))return 5;' in source
source=source.replace('if(argc!=3)return 2;','if(argc!=4)return 2; int marker=std::atoi(argv[3]); if(marker < -1 || marker > 1)return 2;')
source=source.replace('if(sm!=firstsm||active!=expected||tid!=unsigned(t))return 5;',
    'unsigned expected_tag=(expected && marker>=0)?unsigned(marker):unsigned(t); if(sm!=firstsm||active!=expected||tid!=expected_tag){fprintf(stderr,"TAG_MISMATCH t=%d got=%u expected=%u active=%u\\n",t,tid,expected_tag,active);return 5;}')
driver_src=p/'scheduler_writer_trace_driver.cpp';assert not driver_src.exists();driver_src.write_text(source)
driver=p/'scheduler_writer_trace_driver';assert not driver.exists()
cmd=['g++','-O2','-std=c++17','-I'+cuda+'/include',str(driver_src),'-L'+cuda+'/lib64/stubs','-lcuda','-o',str(driver)]
r=subprocess.run(cmd,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT);assert r.returncode==0,r.stdout
result=dict(status='STATIC PASS; runtime pending',variants=records,nop_baseline=v,
            driver=driver.name,driver_sha256=sha(driver.read_bytes()),driver_build_command=cmd,
            target_pcs=[hex(x) for x in target_pcs],target_stall=4,pair_diff_bits=32,pair_diff_bytes=32,
            all_clock_instructions_and_all_other_words_unchanged=True,resource_metadata_identical=True,no_PTX=True,
            R71_liveness=dict(original_references=refs,all_address_and_participation_uses_before_trace=True,
                              only_after_trace_use='existing output tag store at 0x1550',observable_result_marker=True),
            prospective_predictions=[
              'Next-cycle-only exclusion remains redundant at every stall4 writer site.',
              'All clocks and target PCs are fixed, so a reproduced effect is not caused solely by changing the timestamp instruction or target position.',
              'If both source-free writers show large changes, general result/dispatch handling is a candidate; this still does not identify a physical port or scheduling policy.',
              'If neither reproduces the clock effect, preserve a clock-specific or context-dependent explanation.',
              'If only one writer differs, do not generalize to every register-producing operation.',
              'Single-warp ideal issue spacing remains13; retain deviations, do not fit any FA delay.',
              'Using the unchanged NOP binary with writer-marker expectation0/1 must fail the checker, showing the writer result is observed.'],
            full_FA_time_used=False)
(p/'scheduler_writer_static_audit.json').write_text(json.dumps(result,indent=2)+'\n')
print('SCHEDULER_SAME_PC_WRITER_STATIC_PASS_4_VARIANTS',flush=True)
