"""Record finite/nonfinite output effects separately from performance.

Golden failure is expected for destructive probes; kernel crashes are not.
Only runs after the first timing series completed. No source/binary changes.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
P=Path(__file__).resolve().parent
sys.path.insert(0,str(P.parent/'ldred_model_20261127'))
from run_ablation import monitored_run

if __name__=='__main__' and len(sys.argv)>1 and sys.argv[1]=='--child':
    result=subprocess.run(sys.argv[2:])
    print('DIAGNOSTIC_APPLICATION_EXIT',result.returncode,flush=True)
    # Parent validates structured diagnostic output before accepting this run.
    sys.exit(0)

if __name__=='__main__':
    assert (P/'pilot_complete.json').exists(), 'Do not overlap GPU experiments'
    result_path=P/'pilot_output_diagnostics.json'
    if result_path.exists():
        assert '--resume' in sys.argv, 'Use explicit resume after inspecting a stopped run'
    audit=json.loads((P/'pilot_static_audit.json').read_text())
    rows=json.loads(result_path.read_text()) if result_path.exists() else []
    env=dict(os.environ,FA_VERIFY_DIAG='1',FA_OUTPUT_DIGEST='1')
    env.pop('CUDA_DISABLE_PTX_JIT',None);env.pop('CUDA_FORCE_PTX_JIT',None)
    for v in audit['variants']:
        if any(r['arm']==v['arm'] for r in rows):continue
        binary=P/v['filename']; assert hashlib.sha256(binary.read_bytes()).hexdigest()==v['sha256']
        prefix=P/('pilot_finite_q8193_'+v['arm'])
        cmd=[sys.executable,str(Path(__file__).resolve()),'--child',str(binary),'--b=1','--h=16',
             '--q=8193','--k=8193','--d=128','--mask=no','--verify','--warmup_iterations=0','--iterations=1']
        if prefix.with_suffix('.log').exists():
            assert '--resume' in sys.argv, 'Do not overwrite prior evidence'
            # Reuse a terminal, structured output from the stopped audit; never rerun it.
            states=[json.loads(line) for line in prefix.with_suffix('.telemetry.jsonl').read_text().splitlines()]
            assert states and all(not s['foreign'] for s in states)
        else:
            assert monitored_run(cmd,prefix,env,300)
        s=prefix.with_suffix('.log').read_text()
        diag=re.findall(r'\[FA_DIAG\] (\S+) candidate_nonfinite=(\d+) reference_nonfinite=(\d+) first_index=(\d+)',s)
        assert len(diag)==2, s[-2000:]
        rc=int(re.search(r'DIAGNOSTIC_APPLICATION_EXIT (-?\d+)',s)[1])
        # The native example returns -1 (shell 255) for an expected golden failure.
        assert rc in [0,1,255], (v['arm'],rc)
        if rc:
            assert '[FAIL]' in s and ('passed_O: 0' in s or 'passed_LSE: 0' in s)
        if v['arm']=='original':
            assert all(int(d[1])==0 and int(d[2])==0 for d in diag)
            assert 'passed_O: 1' in s and 'passed_LSE: 1' in s
        rows.append(dict(arm=v['arm'],application_exit=rc,diagnostics=diag,
                         passed_O='passed_O: 1' in s,passed_LSE='passed_LSE: 1' in s,
                         digests=re.findall(r'\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)',s),
                         expected_valid_attention=v['arm']=='original'))
        (P/'pilot_output_diagnostics.json').write_text(json.dumps(rows,indent=2)+'\n')
        print('OUTPUT_DIAGNOSTIC',json.dumps(rows[-1]),flush=True)
