"""Serial formal captures, gated on the completed smoke and static reviews."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

H=Path(__file__).resolve().parent
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run',action='store_true');a=ap.parse_args()
    assert sha(H/'run.py')=='71332f8868472f1697563a992ca3e8b8f5181d5728d36b1770e91661cc6eea6b'
    gates={name:json.loads((H/name).read_text()) for name in ('smoke_v1/gate.json','static_review.json')}
    assert gates['smoke_v1/gate.json']['status']=='PASS_SCORE_DRAIN_ALL_SHAPES_AND_STATIC_GATE'
    assert gates['static_review.json']['status']=='PASS_SCORE_DRAIN_STATIC_AUDIT'
    hashes={name:sha(H/name) for name in gates}
    jobs=[('identity',arm,8193) for arm in ('control','skip_steady_drain')]
    jobs += [(phase,arm,q) for phase in ('perf','counters') for q in (170100,510300) for arm in ('control','skip_steady_drain')]
    if not a.run:print(json.dumps(dict(GPU_launches=0,jobs=jobs,gates=hashes)));return
    ledger=H/'suite_v1.json';assert not ledger.exists()
    record=dict(status='RUNNING_SERIAL_SUITE',gates=hashes,driver_sha256=sha(H/'run.py'),jobs=[])
    def save():ledger.write_text(json.dumps(record,indent=2)+'\n')
    save()
    for phase,arm,q in jobs:
        for name,digest in hashes.items():assert sha(H/name)==digest
        out=H/(f'identity_{arm}_v1' if phase=='identity' else f'{phase}_{arm}_{q}_v1')
        assert not out.exists()
        cmd=[sys.executable,'-u',str(H/'run.py'),'--run','--phase',phase,'--arm',arm,'--sequence',str(q),
             '--out-dir',str(out),'--gap-timeout','120','--timeout','1200']
        if arm!='control' and phase!='identity':cmd+=['--control-object',str(H/f'perf_control_{q}_v1/worker/selected.o')]
        row=dict(phase=phase,arm=arm,sequence=q,command=cmd,state='RUNNING');record['jobs'].append(row);save()
        code=subprocess.call(cmd);row.update(exit_code=code,state='FINISHED' if code==0 else 'STOPPED_RETAINED');save()
        if code:raise SystemExit(code)
        p=out/'result.json';r=json.loads(p.read_text());assert r['status']=='PASS_SCORE_DRAIN_'+phase.upper()
        row.update(result=str(p),result_sha256=sha(p),original_eligible=r['eligible']);save()
    record['status']='ALL_TEN_JOBS_COMPLETE_REVIEW_ELIGIBILITY';save();print(record['status'],flush=True)
if __name__=='__main__':main()
