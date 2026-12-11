"""Serial finite smoke matrix. Resume completed jobs; never replace any evidence."""
import argparse
import json
import subprocess
import sys
from run_worker import HERE,ARMS,save,sha

def path(arm,q):
    version=2 if arm=='native_control' and q==8193 else 1
    return HERE/f'smoke_{arm}_{q}_v{version}'

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run',action='store_true');a=ap.parse_args()
    jobs=[(arm,q) for q in (8193,127,8065) for arm in ARMS]
    if not a.run:print(jobs);return
    results=[]
    for arm,q in jobs:
        out=path(arm,q)
        if out.exists():
            r=json.loads((out/'result.json').read_text());assert r['status']=='PASS'
        else:
            subprocess.run([sys.executable,'-u',str(HERE/'run_job.py'),'--run','--mode','smoke','--arm',arm,
                            '--sequence',str(q),'--out-dir',str(out)],check=True)
        subprocess.run([sys.executable,str(HERE/'audit_binary.py'),str(out)],check=True)
        results.append(dict(path=str(out),result_sha256=sha(out/'result.json'),worker_sha256=sha(out/'worker/result.json'),
                            audit_sha256=sha(out/'binary_audit.json')))
        save(HERE/'smoke_matrix.json',dict(status='PARTIAL' if len(results)<len(jobs) else 'ALL_SMOKES_PASSED_SITE_REVIEW_PENDING',rows=results))
        print('SMOKE_COMPLETE',arm,q,flush=True)

if __name__=='__main__':main()
