"""Freeze the first row maximum at common exits, isolate scalar max and LD.RED."""
from pathlib import Path
from collections import Counter
import hashlib,json,shutil,subprocess,sys
H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P))
from prepare_recompiled_corr_policy import parse_sections,encode,opcode,controls
from prepare_lp_correction_patch import canonical,audit_guards
ARMS=('max_keep','scalar_off','plain_load')
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
save=lambda p,x:Path(p).write_text(json.dumps(x,indent=2)+'\n',encoding='utf-8')
CTRL_MASK=((1<<18)-1)<<41
PARENT='1fa1d5c2e94186237a40fe87f438dc0cc5d409871be87ed132bc046ec3ef4145'
COMMON=(0xa650,0xa660,0xa700);SCALAR=(0xa620,0xa630,0xa640);LOAD=(0xa5b0,0xa5c0,0xa5d0,0xa5e0)
def validate(root):
    m=json.loads((root/'manifest.json').read_text());assert m['status']=='CPU_LP_MAX_SOURCE_SNAPSHOT'
    assert {f.relative_to(root/'lp_fa4').as_posix():sha(f) for f in (root/'lp_fa4').rglob('*.py')}==m['files']
    return m
if __name__=='__main__':
    source=P/'lp_full_score_mov_cpu_v1/overlay_v1/control/lp_fa4'
    old=json.loads((source.parent.parent/'manifest.json').read_text())
    assert {f.relative_to(source).as_posix():sha(f) for f in source.rglob('*.py')}==old['arms']['control']['files']
    out=H/'overlay_v1'
    if not out.exists():
        shutil.copytree(source,out/'lp_fa4',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        save(out/'manifest.json',dict(status='CPU_LP_MAX_SOURCE_SNAPSHOT',builder_sha256=sha(__file__),parent=str(source),parent_manifest_sha256=sha(source.parent.parent/'manifest.json'),files=old['arms']['control']['files']))
    validate(out)
    parent=P/'lp_full_score_mov_cpu_v1/smoke_control_native_8193_v1/worker'
    assert sha(parent/'selected.cubin')==PARENT
    d=H/'parent';d.mkdir(exist_ok=True)
    for name in ('selected.cubin','selected.sass','run.json','resources.txt'):
        if (d/name).exists():assert sha(d/name)==sha(parent/name)
        else:shutil.copyfile(parent/name,d/name)
    raw=(d/'selected.cubin').read_bytes();fn,xs=next(iter(parse_sections((d/'selected.sass').read_text()).items()));by={x['pc']:x for x in xs}
    words=encode(xs);assert raw.count(words)==1;base=raw.index(words);og=audit_guards(xs)['guards']
    exact={0x8f60:'FMNMX3 R137, R12, R15, R14, !PT',0xa620:'FMNMX3 R139, R141, R140, R139, !PT',0xa630:'FMNMX R138, R138, R139, !PT',0xa640:'FMNMX R146, R138, R137, !PT',0xa650:'FSETP.NEU.AND P0, PT, R146, -INF , PT',0xa660:'FSEL R138, R146, RZ, P0',0xa700:'FSEL R137, R137, R146, P2',0xbc90:'BRA.U UP1, 0xa4e0'}
    for pc,asm in exact.items():assert canonical(by[pc]['asm'])==asm,(hex(pc),canonical(by[pc]['asm']),asm)
    assert len([x for x in xs if opcode(x).startswith('LDTM.STAT')])==4
    nop=next(x for x in xs if canonical(x['asm'])=='NOP' and controls(x)['rdbar']==controls(x)['wrbar']==7)
    ordinary=[by[pc] for pc in (0x7f90,0x7fa0,0x7fb0,0x7fc0)]
    def make_nop(x):
        assert controls(x)['rdbar']==controls(x)['wrbar']==7
        y=dict(x,lo=nop['lo'],hi=(nop['hi']&~CTRL_MASK)|(x['hi']&CTRL_MASK));assert controls(x)==controls(y);return y
    common=[dict(x) for x in xs]
    for pc in COMMON[:2]:
        x=common[pc//16];assert (x['lo']>>24)&255==146;x['lo']=(x['lo']&~(255<<24))|(137<<24)
    common[COMMON[2]//16]=make_nop(by[COMMON[2]])
    dest=H/'artifacts_v1';assert not (dest/'manifest.json').exists();dest.mkdir(exist_ok=True);variants=[]
    resources=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-resource-usage',str(d/'selected.cubin')],text=True)
    for arm in ARMS:
        for policy,nibble in [('native',None),('skip',7),('execute',15)]:
            expect=[dict(x) for x in common];targets=set(COMMON)
            if arm!='max_keep':
                for pc in SCALAR:expect[pc//16]=make_nop(by[pc]);targets.add(pc)
            if arm=='plain_load':
                for pc,donor in zip(LOAD,ordinary):
                    x=by[pc];y=dict(x,lo=donor['lo'],hi=(donor['hi']&~CTRL_MASK)|(x['hi']&CTRL_MASK))
                    # Same 32 score destinations and TMEM address, no statistic destination.
                    y['lo']=(y['lo']&~(255<<32))|(x['lo']&(255<<32))
                    assert controls(y)==controls(x);expect[pc//16]=y;targets.add(pc)
            for g in og if nibble is not None else []:
                x=expect[g['guard_pc']//16];x['lo']=(x['lo']&~(15<<12))|(nibble<<12);targets.add(x['pc'])
            blob=raw[:base]+encode(expect)+raw[base+len(words):];file=dest/f'{arm}_{policy}.cubin'
            if file.exists():assert file.read_bytes()==blob
            else:file.write_bytes(blob)
            ss=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(file)],text=True);file.with_suffix('.sass').write_text(ss)
            actual=parse_sections(ss)[fn];assert encode(actual)==encode(expect)
            assert canonical(actual[0xa650//16]['asm'])=='FSETP.NEU.AND P0, PT, R137, -INF , PT'
            assert canonical(actual[0xa660//16]['asm'])=='FSEL R138, R137, RZ, P0'
            assert canonical(actual[0xa700//16]['asm'])=='NOP'
            if arm=='plain_load':
                expected=['LDTM.x32 R100, tmem[UR13]','LDTM.x32 R68, tmem[UR11]','LDTM.x32 R36, tmem[UR10+0x40]','LDTM.x32 R4, tmem[UR9+0x60]']
                for pc,a in zip(LOAD,expected):assert canonical(actual[pc//16]['asm'])==a
            delta=[i for i,(a,b) in enumerate(zip(raw,blob)) if a!=b];assert len(raw)==len(blob) and all((i-base)//16*16 in targets for i in delta)
            for a,b in zip(xs,actual):
                if a['pc'] not in targets:assert encode([a])==encode([b])
                if a['pc'] in targets:assert controls(a)==controls(b)
            assert subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-resource-usage',str(file)],text=True)==resources
            counts=Counter(opcode(x) for x in actual);original=Counter(opcode(x) for x in xs)
            changes={k:counts[k]-original[k] for k in set(counts)|set(original) if counts[k]!=original[k]}
            expected={'FSEL':-1,'NOP':1}
            if arm!='max_keep':expected.update({'FMNMX3':-1,'FMNMX':-2,'NOP':4})
            if arm=='plain_load':expected.update({'LDTM.STAT.x32.MAX.F32':-4,'LDTM.x32':4})
            assert changes==expected,(arm,changes)
            variants.append(dict(arm=arm,policy=policy,file=file.name,sha256=sha(file),function_sha256=hashlib.sha256(encode(actual)).hexdigest(),changed_bytes=delta,changed_pcs=sorted(targets),opcode_delta=changes))
    save(dest/'manifest.json',dict(status='PASS_ROWMAX_BINARY_MATRIX_CPU',builder_sha256=sha(__file__),source_manifest_sha256=sha(out/'manifest.json'),parent_cubin_sha256=PARENT,
        parent_worker_sha256=sha(d/'run.json'),parent_sass_sha256=sha(d/'selected.sass'),function=fn,resources=resources,common_pcs=COMMON,scalar_pcs=SCALAR,load_pcs=LOAD,guards=og,variants=variants,
        scope='Steady-state only. First masked maximum remains. All arms freeze running maximum to first value at shared exits. scalar_off removes 3 max instructions; plain_load additionally removes hardware max/stat output while preserving identical score destinations, TMEM addresses and all scheduling fields. Source compiler cannot DCE any downstream work; no correct-FA claim.'))
    print(json.dumps(dict(status='PASS_ROWMAX_BINARY_MATRIX_CPU',variants=9,source_manifest_sha256=sha(out/'manifest.json'))))
