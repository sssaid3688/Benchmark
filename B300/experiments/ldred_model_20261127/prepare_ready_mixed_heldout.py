"""Freeze a prospective test of the existing uniform36 result, with no fit."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;nv='/usr/local/cuda-13.0/bin/'
sha=lambda b:hashlib.sha256(b).hexdigest()
pattern=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pattern,s)]
encode=lambda xs:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
src=p/'ready_mixed_heldout_source';raw=src.read_bytes();xs=parse((p/(src.name+'.sass')).read_text())
old=parse((p/'ready_single_check_source.sass').read_text())
assert xs==old,'Host-only changes must leave all device words unchanged'
k=next(i for i,x in enumerate(xs) if x['asm'].startswith('SYNCS.PHASECHK'))
assert xs[k]['pc']==0x270 and xs[k]['asm']=='SYNCS.PHASECHK.TRANS64 P0, [R21+UR6+0x2bc20], R14'
assert xs[k-1]['asm'].endswith('SR_CLOCKLO') and xs[k+1]['asm'].endswith('SR_CLOCKLO')
assert ((xs[k]['hi']>>46)&7)==0 and ((xs[k+1]['hi']>>52)&63)==0 and ((xs[k]['hi']>>41)&15)==1
# Phase R14 is loaded/shifted before the timing loop, and never overwritten
# between producer and consumer. R21/UR6 likewise remain stable.
assert xs[k+3]['asm']=='SEL R19, RZ, 0x1, !P0' and ((xs[k+3]['hi']>>52)&63)==1
resource=(p/(src.name+'.resources')).read_text()
assert 'STACK:0' in resource and 'LOCAL:0' in resource
assert '.entry' not in (p/(src.name+'.ptx')).read_text()
uniform=json.loads((p/'ready_result_summary.json').read_text())
assert uniform['conditional_result_model_supported'] and uniform['candidate_result_cycles']==36
candidate=json.loads((p/'ready_vector_candidate38_frozen.json').read_text());assert candidate['candidate_cycles']==38
code=encode(xs);assert raw.count(code)==1;at=raw.index(code);variants=[];stored={}
for delay in [2,7]:
    for gap in [3]:
        for wait in [False,True]:
            ys=[dict(x) for x in xs];ys[k]['hi']|=256
            ys[k]['hi']=(ys[k]['hi']&~(15<<41))|(delay<<41)
            ys[k-1]['hi']=(ys[k-1]['hi']&~(15<<41))|(gap<<41)
            ys[k+1]['hi']|=int(wait)<<52
            arm=f'd{delay}_g{gap}_'+('wait' if wait else 'early')
            dest=p/('ready_mixed_heldout_'+arm);assert not dest.exists()
            new=raw[:at]+encode(ys)+raw[at+len(code):];dest.write_bytes(new);dest.chmod(src.stat().st_mode)
            dis=subprocess.check_output([nv+'cuobjdump','--dump-sass',str(dest)],text=True)
            (p/(dest.name+'.sass')).write_text(dis)
            assert encode(parse(dis))==encode(ys)
            assert subprocess.check_output([nv+'cuobjdump','--dump-resource-usage',str(dest)],text=True)==resource
            assert '.entry' not in subprocess.check_output([nv+'cuobjdump','--dump-ptx',str(dest)],text=True)
            stored[delay,gap,wait]=new
            variants.append(dict(arm=arm,delay=delay,gap=gap,wait=wait,file=dest.name,sha256=sha(new)))
        aa,bb=stored[delay,gap,False],stored[delay,gap,True]
        diff=[i for i,(a,b) in enumerate(zip(aa,bb)) if a!=b]
        assert diff==[at+xs[k+1]['pc']+14] and aa[diff[0]]^bb[diff[0]]==16
plan=dict(status='STATIC PASS; prospective mixed38 holdout frozen BEFORE any mixed GPU launch',
          variants=variants,source_sha256=sha(raw),host_only_device_words_identical=True,
          device_instruction_count=len(xs),no_PTX_fallback=True,resource_usage=resource,
          pair_change='Exactly one end-clock wait bit; producer delay/start gap separately controlled',
          independent_result_prediction=38,uniform_summary_sha256=sha((p/'ready_result_summary.json').read_bytes()),
          training_on_this_experiment=False,candidate38_source_sha256=sha((p/'ready_vector_candidate38_frozen.json').read_bytes()),formula='early=gap+producer_delay; wait=gap+max(38,producer_delay)',
          warmups=10,samples=10,active_mask=1,smoke=dict(offsets=[16,32],phases=[0,1],complete=[0,1],windows=2),
          configs=[dict(offset=16,phase=0,windows=64,complete=1),dict(offset=32,phase=0,windows=64,complete=1),
                   dict(offset=16,phase=1,windows=64,complete=0),dict(offset=32,phase=1,windows=64,complete=0)],
          forward_order=[v['arm'] for v in variants],reverse_order=[v['arm'] for v in reversed(variants)],
          prediction_tolerance_cycles=1,acceptance='All formal min/median within1cycle; all raw outputs/timestamps valid; no outlier discard/no refit.',
          ordinary_launches=672,processes=12,full_FA_timing_used=False,SourceCounters=False,globaltimer=False,
          scope='Ready checks using mixed register+uniform shared address; native URZ form and mixed execution load not yet tested.')
f=p/'ready_mixed_heldout_plan.json';assert not f.exists();f.write_text(json.dumps(plan,indent=2)+'\n')
print('READY_MIXED_HELDOUT_STATIC_PASS',len(xs),len(variants),flush=True)
