"""Audit finite native control; its observed timing is diagnostic, never a model parameter."""
from pathlib import Path
import csv,hashlib,json,re,statistics,struct

p=Path(__file__).resolve().parent
sha=lambda b:hashlib.sha256(b).hexdigest()
static=json.loads((p/'native_reuse_static_audit.json').read_text())
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
xs=list(re.finditer(pat,(p/'ldred32.sass').read_text()));assert len(xs)==4936
native_text=b''.join(struct.pack('<QQ',int(x[3],16),int(x[4],16)) for x in xs)
changed_text=bytearray(native_text)
for c in static['changes']:
    at=int(c['pc'],16)+8;hi=struct.unpack_from('<Q',changed_text,at)[0]
    struct.pack_into('<Q',changed_text,at,hi^int(c['xor_high'],16))
changed_text=bytes(changed_text);assert len(changed_text)==78976
rows=json.loads((p/'native_reuse_runs.json').read_text())
assert len(rows)==14
for v in static['variants']:assert sha((p/v['filename']).read_bytes())==v['sha256']
telemetry=[]
for r in rows:
    f=p/(r['key']+'.telemetry.jsonl');samples=[json.loads(s) for s in f.read_text().splitlines()]
    assert samples and not any(s['foreign'] for s in samples)
    telemetry.append(dict(file=f.name,sha256=sha(f.read_bytes()),samples=len(samples)))
gold=[r for r in rows if r['kind']=='golden'];assert len(gold)==6
for rep in range(3):
    pair=[r for r in gold if r['rep']==rep];assert len(pair)==2 and pair[0]['digests']==pair[1]['digests']
perf=[r for r in rows if r['kind']!='golden'];assert len(perf)==8
assert len({json.dumps(r['digests']) for r in perf})==1
assert len({json.dumps(r['attributes']) for r in perf if r['kind']=='nsys'})==1
for r in perf:
    if r['kind']!='ncu':continue
    report=(p/(r['key']+'.ncu-rep')).read_bytes()
    expected=native_text if r['arm']=='original' else changed_text
    other=changed_text if r['arm']=='original' else native_text
    assert report.count(expected)==1 and report.count(other)==0 and report.count(b'\x7fELF')==1
    r['report_module_full_78976_byte_text_matches']=True
    r['report_sha256']=sha(report)
    log=(p/(r['key']+'.log')).read_text()
    pass_lines=[line.strip() for line in log.splitlines() if line.startswith('==PROF== Profiling ')]
    assert len(pass_lines)==10 and all(re.search(r'\b1 pass(?:\b|es)',s) for s in pass_lines),len(pass_lines)
    data=list(csv.reader((p/(r['key']+'.csv')).open(newline='')))
    hi=next(i for i,row in enumerate(data) if 'gpu__time_duration.sum' in row)
    headers=data[hi];units=dict(zip(headers,data[hi+1]));entries=[dict(zip(headers,x)) for x in data[hi+2:] if len(x)==len(headers) and x[0].isdigit()]
    assert len(entries)==10
    val=lambda x,k:float(x[k].replace(',',''))
    assert units['gpu__time_duration.sum'] in ('nsecond','ns')
    assert units['gpc__cycles_elapsed.avg.per_second'] in ('cycle/second','cycle/s','hz')
    r.update(ms=[val(x,'gpu__time_duration.sum')/1e6 for x in entries],
             mhz=[val(x,'gpc__cycles_elapsed.avg.per_second')/1e6 for x in entries],
             elapsed_sm_cycles=[val(x,'sm__cycles_elapsed.avg') for x in entries],
             units=units,one_pass_per_kernel=True)
summary=[]
for mode in ['nsys','ncu']:
    group=[r for r in perf if r['kind']==mode]
    rec=dict(mode=mode,arms={})
    for arm in ['original','softmax_fma_reuse_off']:
        part=[r for r in group if r['arm']==arm];assert len(part)==2
        ms=[x for r in part for x in r['ms']];assert len(ms)==20
        a=dict(ms=ms,best_ms=min(ms),median_ms=statistics.median(ms),range_ms=[min(ms),max(ms)],
               runs=[dict(key=r['key'],best_ms=min(r['ms']),median_ms=statistics.median(r['ms'])) for r in part])
        if mode=='ncu':
            mhz=[x for r in part for x in r['mhz']];cy=[x for r in part for x in r['elapsed_sm_cycles']]
            a.update(mhz=mhz,mhz_range=[min(mhz),max(mhz)],elapsed_sm_cycles=cy,best_elapsed_sm_cycles=min(cy))
        rec['arms'][arm]=a
    a=rec['arms']['original'];b=rec['arms']['softmax_fma_reuse_off']
    rec.update(best_time_ratio_off_over_original=b['best_ms']/a['best_ms'],
               median_time_ratio_off_over_original=b['median_ms']/a['median_ms'])
    if mode=='ncu':rec['best_elapsed_cycles_ratio_off_over_original']=b['best_elapsed_sm_cycles']/a['best_elapsed_sm_cycles']
    summary.append(rec)
result=dict(status='PASS',static_patch_bits=27,golden_runs=6,golden_q=[129,8193,8193],
            all_golden_digest_pairs_identical=True,long_shape_all_8_digests_identical=True,
            long_shape_golden_performed=False,perf_runs=8,retained_kernel_samples=80,
            ordinary_perf_launches=160,ncu_internal_passes_per_profiled_kernel=1,
            all_four_NCU_report_module_texts_match_exact_including_control_bits=True,
            telemetry=telemetry,performance=summary,all_run_records=rows,
            theory_parameters_changed=False,full_FA_timing_used_for_theory=False,
            limitation='Existing FFMA2 reuse hints only; all other reuse/yield choices unchanged. Sampling is finite; digests are not a collision-free proof.')
(p/'native_reuse_result_audit.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(dict(status=result['status'],summary=[{k:v for k,v in s.items() if k!='arms'} for s in summary]),indent=2))
