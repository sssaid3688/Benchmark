"""Both H40 shapes, four parent variants, off/on/on/off; sequential GPU only."""
import argparse
import json
import subprocess
import sys
from run_worker import HERE,ARMS,sha,save
from run_smokes import path

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run',action='store_true');a=ap.parse_args()
    jobs=[(q,arm,i,v) for q in (170100,510300) for arm in ARMS for i,v in enumerate(('off','probe','probe','off'))]
    if not a.run:print(jobs);return
    assert len(jobs)==32
    for arm in ARMS:
        for q in (127,8065,8193):
            r=json.loads((path(arm,q)/'worker/result.json').read_text());assert r['status']=='PASS' and r['repeat_bitwise_equal'] and r['off_on_bitwise_equal']
        audit=json.loads((path(arm,8193)/'binary_audit.json').read_text())
        assert audit['status']=='PASS_PARENT_TEXT_PROTECTED_COUNTS_AND_TIMER_SITES'
    provenance={n:sha(HERE/n) for n in ('run_worker.py','run_job.py','resident_gap.py','audit_binary.py','run_perf_suite.py','overlay_v1/manifest.json')}
    output=HERE/'perf_suite.json'
    if output.exists():assert json.loads(output.read_text())['provenance']==provenance
    rows=[]
    for q,arm,i,v in jobs:
        out=HERE/f'capture_{arm}_{q}_{i}_{v}_v1'
        if out.exists():
            result=json.loads((out/'result.json').read_text());assert result['status']=='PASS'
        else:
            subprocess.run([sys.executable,'-u',str(HERE/'run_job.py'),'--run','--mode','capture','--arm',arm,
                            '--sequence',str(q),'--variant',v,'--gate',str(path(arm,8193)/'worker/result.json'),
                            '--out-dir',str(out)],check=True)
        subprocess.run([sys.executable,str(HERE/'audit_binary.py'),str(out)],check=True)
        result=json.loads((out/'result.json').read_text())
        rows.append(dict(directory=out.name,result_sha256=sha(out/'result.json'),worker_sha256=sha(out/'worker/result.json'),
                         audit_sha256=sha(out/'binary_audit.json'),samples_ms=result['samples_ms'],original_eligible=result['eligible']))
        save(output,dict(status='ALL_32_CAPTURES_COMPLETE_REVIEW_OBSERVATIONS' if len(rows)==32 else 'PARTIAL',
                         provenance=provenance,rows=rows))
        print('CAPTURE_COMPLETE',arm,q,i,v,result['samples_ms'],'eligible',result['eligible'],flush=True)

if __name__=='__main__':main()
