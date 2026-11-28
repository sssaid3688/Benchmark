"""Verify model reproduction and commit only explicitly listed task files."""
from pathlib import Path
import hashlib,json,subprocess,sys
p=Path(__file__).resolve().parent;root=p.parents[2];sha=lambda b:hashlib.sha256(b).hexdigest()
plan=json.loads((p/'address_ready_checkpoint_plan.json').read_text())
def git(*args):return subprocess.check_output(['git',*args],cwd=root,text=True).strip()
assert git('rev-parse','HEAD')==plan['parent']
prior_staged=set(git('diff','--cached','--name-only').splitlines())
assert prior_staged<=set(plan['prior_staged_files']),'Unrelated staged changes; do not overwrite'
for n in prior_staged:
    b=subprocess.check_output(['git','show',':'+n],cwd=root)
    assert sha(b) in [plan['prior_staged_files'][n],plan['files'].get(n)],n
for n,h in plan['files'].items():assert sha((root/n).read_bytes())==h,n
for n,h in plan['remote_performance_sha256'].items():assert sha((p/n).read_bytes())==h,n
for n,h in plan['raw_archives'].items():assert sha((p/n).read_bytes())==h,n
recompute=['ceiling_comparison.json','THEORETICAL_CEILING.md','READY_ADDRESS_CALIBRATION.md','READY_SINGLE_CHECK_NEXT.md']
before={n:sha((p/n).read_bytes()) for n in recompute}
for script in ['ceiling_comparison.py','write_address_ready_reports.py']:
    subprocess.run([sys.executable,str(p/script)],check=True,capture_output=True,text=True)
assert before=={n:sha((p/n).read_bytes()) for n in recompute}
names=sorted(plan['files']);sass=[n for n in names if n.endswith('.sass')];other=[n for n in names if not n.endswith('.sass')]
subprocess.run(['git','add','--',*other],cwd=root,check=True)
subprocess.run(['git','add','-f','--',*sass],cwd=root,check=True)
staged=set(git('diff','--cached','--name-only').splitlines());assert staged and staged<=set(names)
subprocess.run(['git','diff','--cached','--check'],cwd=root,check=True)
subprocess.run(['git','-c','user.name=sssaid3688','-c','user.email=2783410803@qq.com','commit','-m',
                'Validate vector and mixed barrier results and close conditional resource model'],cwd=root,check=True)
commit=git('rev-parse','HEAD')
assert git('rev-parse','HEAD^')==plan['parent']
for n,h in plan['files'].items():
    blob=subprocess.check_output(['git','show','HEAD:'+n],cwd=root);assert sha(blob)==h,n
assert set(git('diff-tree','--no-commit-id','--name-only','-r','HEAD').splitlines())<=set(names)
for n,h in plan['remote_performance_sha256'].items():assert sha((p/n).read_bytes())==h,n
status=git('status','--short','--untracked-files=no');assert status.strip()=='T cutlass',status
apps=subprocess.check_output(['nvidia-smi','--query-compute-apps=pid,process_name,used_memory','--format=csv,noheader'],text=True).strip()
record=dict(status='PASS',commit=commit,parent=plan['parent'],files=plan['files'],all_committed_bytes_verified=True,
            current_model_and_reports_recomputed_on_remote=True,current_ready=plan['current_ready'],current_bound=plan['bound'],
            current_graph_exact=plan['current_graph_exact'],actual_bottleneck_proven=False,
            unchanged_performance_sha256=plan['remote_performance_sha256'],tracked_status=status,gpu_apps=apps)
(p/'address_ready_checkpoint_commit.json').write_text(json.dumps(record,indent=2)+'\n')
print(json.dumps({k:v for k,v in record.items() if k!='files'},indent=2))
