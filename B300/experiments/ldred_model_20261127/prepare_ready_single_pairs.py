"""Static native-address single-check controls; freeze protocol before GPU use."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;nv='/usr/local/cuda-13.0/bin/';sha=lambda b:hashlib.sha256(b).hexdigest()
pattern=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pattern,s)]
encode=lambda xs:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
src=p/'ready_single_driver_source';raw=src.read_bytes();xs=parse((p/(src.name+'.sass')).read_text())
assert xs==parse((p/'ready_single_uniform_source.sass').read_text()),'Host-only driver changed device code'
assert len(xs)==len({x['pc'] for x in xs}) and all(x['pc']==i*16 for i,x in enumerate(xs))
checks=[x for x in xs if x['asm'].startswith('SYNCS.PHASECHK')];assert len(checks)==1
check=checks[0];k=xs.index(check);start,end=xs[k-1],xs[k+1]
assert start['asm'].endswith('SR_CLOCKLO') and end['asm'].endswith('SR_CLOCKLO')
assert re.fullmatch(r'SYNCS.PHASECHK.TRANS64 P\d, \[UR\d+\+0x2bc20\], R\d+',check['asm'])
assert sum('SR_CLOCKLO' in x['asm'] for x in xs)==2
assert not any('NANOSLEEP' in x['asm'] or re.match(r'(?:@\S+ )?(LDL|STL)',x['asm']) for x in xs)
tag=(check['hi']>>46)&7;assert tag<6 and ((check['hi']>>41)&15)==1
assert ((end['hi']>>52)&63)==0
assert ((start['hi']>>41)&15)==1 and ((start['hi']>>52)&63)==1<<tag
consumer=next(x for x in xs[k+2:] if x['asm'].startswith('SEL '))
assert ((consumer['hi']>>52)&63)&(1<<tag)
ref=parse((p/'wait_mode_encoding.sass').read_text())
a=next(x for x in ref if x['asm'].startswith('SYNCS.PHASECHK.TRANS64.TRYWAIT'))
b=next(x for x in ref if x['asm'].startswith('@!P0 SYNCS.PHASECHK.TRANS64 '))
assert (a['lo']&~(15<<12))==(b['lo']&~(15<<12)) and ((a['hi']^b['hi'])&((1<<41)-1))==256
assert not check['hi']&256
code=encode(xs);assert raw.count(code)==1;offset=raw.index(code)
resource=(p/(src.name+'.resources')).read_text();assert 'LOCAL:0' in resource and 'STACK:0' in resource
assert '.entry' not in (p/(src.name+'.ptx')).read_text()
variants=[];contents={}
for gap in [1,3,7]:
    for wait in [0,1]:
        ys=[dict(x) for x in xs]
        ys[k]['hi']|=256
        ys[k]['asm']=ys[k]['asm'].replace('SYNCS.PHASECHK.TRANS64 ','SYNCS.PHASECHK.TRANS64.TRYWAIT ')
        ys[k-1]['hi']=(ys[k-1]['hi']&~(15<<41))|(gap<<41)
        ys[k+1]['hi']|=wait<<(52+tag)
        arm=f'g{gap}_'+('wait' if wait else 'early');dest=p/('ready_single_'+arm);assert not dest.exists()
        new=raw[:offset]+encode(ys)+raw[offset+len(code):]
        assert new[:offset]==raw[:offset] and new[offset+len(code):]==raw[offset+len(code):]
        dest.write_bytes(new);dest.chmod(src.stat().st_mode)
        dis=subprocess.check_output([nv+'cuobjdump','--dump-sass',str(dest)],text=True)
        (p/(dest.name+'.sass')).write_text(dis);assert parse(dis)==ys
        assert subprocess.check_output([nv+'cuobjdump','--dump-resource-usage',str(dest)],text=True)==resource
        assert '.entry' not in subprocess.check_output([nv+'cuobjdump','--dump-ptx',str(dest)],text=True)
        contents[gap,wait]=new
        variants.append(dict(arm=arm,gap=gap,wait=bool(wait),file=dest.name,sha256=sha(new)))
    aa,bb=contents[gap,0],contents[gap,1]
    diffs=[i for i,(a,b) in enumerate(zip(aa,bb)) if a!=b]
    assert diffs==[offset+end['pc']+14] and aa[diffs[0]]^bb[diffs[0]]==1<<(tag+4)
plan=dict(status='STATIC PASS; protocol frozen BEFORE GPU launches',
          code_instructions=len(xs),clock_start=start,check=check,clock_end=end,result_consumer=consumer,
          tag=tag,resource_usage=resource,host_only_driver_device_words_identical=True,
          no_PTX_fallback=True,no_spills=True,source_sha256=sha(raw),
          variants=variants,main_pair_only_changed_bit='end-clock scoreboard wait bit52+tag in upper64word',
          common_change='single TEST to TRY mode bit8; gap controls change only start-clock delay bits41:44',
          warmups=10,samples=10,smoke='both ready and false states for each of6 variants; all predicates checked',
          training=dict(gap=1,mask=1,windows=32,order=['g1_early','g1_wait'],
                        statistic='median of per-window spans from10 postwarm launches, including first internal window',
                        candidate_formula='L = median(wait)-median(early)+1; diagnostic only unless all predeclared clock/holdout checks pass',
                        required_early_span_cycles=2),
          heldout=dict(gaps=[1,3,7],masks=[1,3,17],windows=[32,128],
                       forward_order=[v['arm'] for v in variants],reverse_order=[v['arm'] for v in reversed(variants)],
                       one_warp_prediction='early=gap+1; wait=gap+L, using frozen training L',
                       median_tolerance_cycles=1,minimum_tolerance_cycles=1,
                       no_outlier_discard=True,multiwarp='diagnostic transfer only; no blanket equal-latency assertion under contention'),
          gate='Reject simple instruction-latency identification if early clock baseline is inconsistent or any one-warp heldout median/minimum exceeds tolerance; preserve all failures without retuning.',
          limits=['Clock issue/read semantics must pass controls before identifying PHASECHK result latency.',
                  'Uniform address class and shared resource footprint match tested native form, not complete native load/arbitration.',
                  'A surviving parameter is conditional, not universal nor proof of actual FA bottleneck.'],
          full_FA_timing_used=False,SourceCounters=False,globaltimer=False)
(p/'ready_single_plan.json').write_text(json.dumps(plan,indent=2)+'\n')
print(json.dumps({k:plan[k] for k in ['status','code_instructions','tag','resource_usage','training','heldout']},indent=2))
