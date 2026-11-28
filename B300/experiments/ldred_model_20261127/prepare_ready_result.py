"""Retain sufficient issue spacing before waiting on PHASECHK's write tag."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;nv='/usr/local/cuda-13.0/bin/';sha=lambda b:hashlib.sha256(b).hexdigest()
pattern=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pattern,s)]
encode=lambda xs:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
src=p/'ready_result_source';raw=src.read_bytes();xs=parse((p/(src.name+'.sass')).read_text())
assert xs==parse((p/'ready_single_driver_source.sass').read_text()),'Host-only change altered device words'
k=next(i for i,x in enumerate(xs) if x['asm'].startswith('SYNCS.PHASECHK'))
assert xs[k]['pc']==0x2a0 and xs[k-1]['asm'].endswith('SR_CLOCKLO') and xs[k+1]['asm'].endswith('SR_CLOCKLO')
assert xs[k]['asm']=='SYNCS.PHASECHK.TRANS64 P0, [UR4+0x2bc20], R14'
assert ((xs[k]['hi']>>46)&7)==0 and ((xs[k+1]['hi']>>52)&63)==0
assert ((xs[k]['hi']>>41)&15)==1
resource=(p/(src.name+'.resources')).read_text();assert 'STACK:0' in resource and 'LOCAL:0' in resource
assert '.entry' not in (p/(src.name+'.ptx')).read_text()
code=encode(xs);assert raw.count(code)==1;at=raw.index(code);variants=[];stored={}
for delay in [2,3]:
    for gap in [1,3,7]:
        for wait in [False,True]:
            ys=[dict(x) for x in xs];ys[k]['hi']|=256
            ys[k]['hi']=(ys[k]['hi']&~(15<<41))|(delay<<41)
            ys[k-1]['hi']=(ys[k-1]['hi']&~(15<<41))|(gap<<41)
            ys[k+1]['hi']|=int(wait)<<52
            arm=f'd{delay}_g{gap}_'+('wait' if wait else 'early');dest=p/('ready_result_'+arm);assert not dest.exists()
            new=raw[:at]+encode(ys)+raw[at+len(code):];dest.write_bytes(new);dest.chmod(src.stat().st_mode)
            dis=subprocess.check_output([nv+'cuobjdump','--dump-sass',str(dest)],text=True);(p/(dest.name+'.sass')).write_text(dis)
            assert encode(parse(dis))==encode(ys)
            assert subprocess.check_output([nv+'cuobjdump','--dump-resource-usage',str(dest)],text=True)==resource
            assert '.entry' not in subprocess.check_output([nv+'cuobjdump','--dump-ptx',str(dest)],text=True)
            stored[delay,gap,wait]=new;variants.append(dict(arm=arm,delay=delay,gap=gap,wait=wait,file=dest.name,sha256=sha(new)))
        aa,bb=stored[delay,gap,False],stored[delay,gap,True]
        diff=[i for i,(a,b) in enumerate(zip(aa,bb)) if a!=b]
        assert diff==[at+xs[k+1]['pc']+14] and aa[diff[0]]^bb[diff[0]]==16
plan=dict(status='STATIC PASS; frozen before result-spacing GPU calibration',variants=variants,
          host_only_driver_device_words_identical=True,no_PTX_fallback=True,resource_usage=resource,
          only_pair_change='one end-clock wait bit; producer-delay and start-gap controls are separate explicit fields',
          source_sha256=sha(raw),start_pc='0x290',check_pc='0x2a0',end_pc='0x2b0',
          warmups=10,samples=10,training_order=['d2_g1_early','d2_g1_wait'],
          training=dict(mask=1,windows=32,formula='L=median(wait)-median(early)+2',required_early_span=3),
          prediction='early=gap+producer_delay; wait=gap+max(L,producer_delay)',
          heldout=dict(producer_delays=[2,3],start_gaps=[1,3,7],windows=[32,128],mask=1,
                       forward_reverse=True,median_tolerance=1,minimum_tolerance=1,no_outlier_discard=True),
          acceptance='Training early minimum/median must equal3; all formal single-warp minimum/median predictions within1cycle; no retuning.',
          forward_order=[v['arm'] for v in variants],reverse_order=[v['arm'] for v in reversed(variants)],
          ordinary_launches=1024,full_FA_timing_used=False,SourceCounters=False,globaltimer=False,
          limitations=['Conditional ready-state uniform-address check; no full native mixed-context transfer proof.',
                       'Delay1 write-tag observation was non-identifying; it is not reused as a hardware latency.'])
(p/'ready_result_plan.json').write_text(json.dumps(plan,indent=2)+'\n');print('READY_RESULT_STATIC_PASS',len(variants),flush=True)
