"""Read-only matched-shape, fixed-O comparisons with retained raw evidence."""
import json,sys
from pathlib import Path
from prepare import H,P,sha,save
sys.path.insert(0,str(P))
from run_combo_counters import OPS,INST,READ,WRITE,integer
TC='sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'
TM='sm__mem_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'
def num(s):return float(str(s).replace(',',''))
def reduction(a,b):return 100*(1-b/a)

if __name__=='__main__':
    review=json.loads((H/'observation_review.json').read_text());obs={r['directory']:r for r in review['rows']}
    rows=[];samples=[]
    for phase in ('perf','counters'):
        s=json.loads((H/(phase+'_suite.json')).read_text());assert s['status']=='COMPLETE' and len(s['runs'])==8
    for q in (170100,510300):
        for pol in ('skip','execute'):
            arms=[]
            for arm in ('control','score_mov'):
                pp=H/f'perf_{arm}_{pol}_{q}_v1/result.json';cp=H/f'counters_{arm}_{pol}_{q}_v1/result.json'
                pr=json.loads(pp.read_text());cr=json.loads(cp.read_text())
                assert pr['status']=='PASS_FULL_SCORE_EXP_PERF' and cr['status']=='PASS_FULL_SCORE_EXP_COUNTERS'
                assert obs[pp.parent.name]['admitted'] and obs[cp.parent.name]['admitted'],(pp.parent.name,cp.parent.name)
                assert pr['selected_cubin_sha256']==cr['selected_cubin_sha256'] and cr['actual_full_function_bytes_match'] and cr['selected_source_matches']
                assert pr['worker_sha256']==cr['worker_sha256']==sha(H/'worker.py')
                assert pr['source_manifest_sha256']==cr['source_manifest_sha256']==sha(H/'overlay_v1/manifest.json')
                assert pr['shape']==cr['shape']==[1,40,q,128] and pr['warmup']==cr['warmup']==10
                m=cr['metrics'];W=40*((q+255)//256)*((q+127)//128)
                assert integer(m[OPS])==4*W*256*128*128 and integer(m[INST])==16*W
                d=dict(arm=arm,shape=pr['shape'],policy=pol,samples_ms=pr['samples_ms'],min_ms=min(pr['samples_ms']),
                    cycles_per_W=cr['cycles_per_W'],MHz=cr['MHz'],tensor_active_pct=num(m[TC]),tmem_active_pct=num(m[TM]),
                    tensor_cycles_per_W=cr['cycles_per_W']*num(m[TC])/100,ops=integer(m[OPS]),tensor_instructions=integer(m[INST]),
                    raw_reads=integer(m[READ]),raw_writes=integer(m[WRITE]),replay_passes=cr['replay_passes'],
                    perf_result_sha256=sha(pp),counter_result_sha256=sha(cp),cubin_sha256=cr['selected_cubin_sha256'])
                d['equivalent_dense_TFLOPS']=4*40*q*q*128/d['min_ms']/1e9
                arms.append(d);samples.append(d)
            a,b=arms
            for k in ('ops','tensor_instructions','raw_reads','raw_writes'):assert a[k]==b[k],(q,pol,k,a[k],b[k])
            rows.append(dict(shape=a['shape'],policy=pol,control=a,score_mov=b,
                time_reduction_pct=reduction(a['min_ms'],b['min_ms']),cycle_reduction_pct=reduction(a['cycles_per_W'],b['cycles_per_W']),
                MHz_change_pct=100*(b['MHz']/a['MHz']-1)))
    save(H/'summary.json',dict(status='PASS_FULL_SCORE_EXP_MATCHED_RESULTS',summarizer_sha256=sha(__file__),
        gate_sha256=sha(H/'gate.json'),dataflow_sha256=sha(H/'dataflow.json'),review_sha256=sha(H/'observation_review.json'),comparisons=rows,samples=samples,
        caveat='Diagnostic score exp replaced by identity; actual opcode delta only EX2 -256. Source recompilation, not correct FA. NSYS min of two device durations; NCU collected independently, no cross-capture clock correction.'))
    print(json.dumps([dict(sequence=r['shape'][2],policy=r['policy'],ms=[r['control']['min_ms'],r['score_mov']['min_ms']],
                          cycles=[r['control']['cycles_per_W'],r['score_mov']['cycles_per_W']],time_reduction_pct=r['time_reduction_pct'],cycle_reduction_pct=r['cycle_reduction_pct']) for r in rows],indent=2))
