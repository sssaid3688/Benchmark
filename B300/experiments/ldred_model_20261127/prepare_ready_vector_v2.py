"""Freeze a prospective test of the existing uniform36 result, with no fit."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;nv='/usr/local/cuda-13.0/bin/'
sha=lambda b:hashlib.sha256(b).hexdigest()
pattern=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pattern,s)]
encode=lambda xs:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
src=p/'ready_vector_v2_source';raw=src.read_bytes();xs=parse((p/(src.name+'.sass')).read_text())
assert any(x['asm']=='SHFL.BFLY PT, R15, R0, R15, 0x1f' for x in xs), 'Vector shuffle must survive compilation'
assert any(x['asm']=='STS.64 [R15+URZ+0x2bc20], R2' or x['asm'].endswith('STS.64 [R15+URZ+0x2bc20], R2') for x in xs)
k=next(i for i,x in enumerate(xs) if x['asm'].startswith('SYNCS.PHASECHK'))
assert xs[k]['pc']==0x290 and xs[k]['asm']=='SYNCS.PHASECHK.TRANS64 P0, [R15+URZ+0x2bc20], R14'
assert xs[k-1]['asm'].endswith('SR_CLOCKLO') and xs[k+1]['asm'].endswith('SR_CLOCKLO')
assert ((xs[k]['hi']>>46)&7)==1 and ((xs[k+1]['hi']>>52)&63)==0 and ((xs[k]['hi']>>41)&15)==1
# Phase R14 is loaded/shifted before the timing loop, and never overwritten
# between producer and consumer. R15 likewise remain stable.
assert xs[k+3]['asm']=='SEL R21, RZ, 0x1, !P0' and ((xs[k+3]['hi']>>52)&63)==2
resource=(p/(src.name+'.resources')).read_text()
assert 'STACK:0' in resource and 'LOCAL:0' in resource
assert '.entry' not in (p/(src.name+'.ptx')).read_text()
uniform=json.loads((p/'ready_result_summary.json').read_text())
assert uniform['conditional_result_model_supported'] and uniform['candidate_result_cycles']==36
code=encode(xs);assert raw.count(code)==1;at=raw.index(code);variants=[];stored={}
for delay in [2,3]:
    for gap in [1,7]:
        for wait in [False,True]:
            ys=[dict(x) for x in xs];ys[k]['hi']|=256
            ys[k]['hi']=(ys[k]['hi']&~(15<<41))|(delay<<41)
            ys[k-1]['hi']=(ys[k-1]['hi']&~(15<<41))|(gap<<41)
            ys[k+1]['hi']|=int(wait)<<53
            arm=f'd{delay}_g{gap}_'+('wait' if wait else 'early')
            dest=p/('ready_vector_v2_'+arm);assert not dest.exists()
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
        assert diff==[at+xs[k+1]['pc']+14] and aa[diff[0]]^bb[diff[0]]==32
plan=dict(status='STATIC PASS; prospective uniform36 transfer frozen BEFORE any vector-v2 GPU launch',
          variants=variants,source_sha256=sha(raw),host_output_saved_before_assertions=True,compiler_vector_address_verified=True,
          device_instruction_count=len(xs),no_PTX_fallback=True,resource_usage=resource,
          pair_change='Exactly one end-clock wait bit; producer delay/start gap separately controlled',
          independent_result_prediction=36,uniform_summary_sha256=sha((p/'ready_result_summary.json').read_bytes()),
          training_on_this_experiment=False,formula='early=gap+producer_delay; wait=gap+max(36,producer_delay)',
          warmups=10,samples=10,active_mask=1,smoke=dict(offsets=[0,64],phases=[0,1],complete=[0,1],windows=2),
          configs=[dict(offset=0,phase=0,windows=32,complete=1),dict(offset=64,phase=0,windows=128,complete=1),
                   dict(offset=0,phase=1,windows=128,complete=0),dict(offset=64,phase=1,windows=32,complete=0)],
          forward_order=[v['arm'] for v in variants],reverse_order=[v['arm'] for v in reversed(variants)],
          prediction_tolerance_cycles=1,acceptance='All formal min/median within1cycle; all raw outputs/timestamps valid; no outlier discard/no refit.',
          ordinary_launches=1344,processes=24,full_FA_timing_used=False,SourceCounters=False,globaltimer=False,
          scope='Ready checks using vector+URZ shared address; stable operands, producer delay2/3. Native mixed execution load not yet tested.')
f=p/'ready_vector_v2_plan.json';assert not f.exists();f.write_text(json.dumps(plan,indent=2)+'\n')
print('READY_VECTOR_V2_STATIC_PASS',len(xs),len(variants),flush=True)
