"""Commit only the explicit native-reuse diagnostic text manifest."""
from pathlib import Path
import hashlib,json,subprocess
p=Path(__file__).resolve().parent
repo=Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model')
plan=json.loads((p/'native_reuse_commit_plan.json').read_text())
git=lambda *a:subprocess.check_output(['git',*a],cwd=repo,text=True).strip()
assert git('rev-parse','HEAD')==plan['parent']
prefix='B300/experiments/ldred_model_20261127/'
paths=[]
for name,digest in plan['files'].items():
    assert Path(name).name==name
    assert hashlib.sha256((p/name).read_bytes()).hexdigest()==digest,name
    paths.append(prefix+name)
paths.append(prefix+'native_reuse_commit_plan.json')
assert set(filter(None,git('diff','--cached','--name-only').splitlines()))<=set(paths), 'Unrelated staged content'
subprocess.run(['git','add','--',*paths],cwd=repo,check=True)
assert set(git('diff','--cached','--name-only').splitlines())<=set(paths)
subprocess.run(['git','diff','--cached','--check'],cwd=repo,check=True)
subprocess.run(['git','-c','user.name=sssaid3688','-c','user.email=2783410803@qq.com',
                'commit','-m','Audit native FA operand reuse transfer with exact binary controls'],cwd=repo,check=True)
result=dict(parent=plan['parent'],commit=git('rev-parse','HEAD'),branch=git('branch','--show-current'),
            committed_paths=git('diff-tree','--no-commit-id','--name-only','-r','HEAD').splitlines(),
            tracked_status=git('status','--short','--untracked-files=no'))
(p/'native_reuse_commit.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))
