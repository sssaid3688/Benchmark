"""Commit the explicit owned-text plan, preserving unrelated tracked changes."""
from pathlib import Path
import hashlib,json,subprocess
p=Path(__file__).resolve().parent;repo=Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model')
m=json.loads((p/'scheduler_control_commit_plan.json').read_text())
git=lambda *a:subprocess.check_output(['git',*a],cwd=repo,text=True).strip()
assert git('rev-parse','HEAD')==m['parent']
prefix='B300/experiments/ldred_model_20261127/'
paths=[]
for n,h in m['files'].items():
    assert Path(n).name==n and hashlib.sha256((p/n).read_bytes()).hexdigest()==h,n
    paths.append(prefix+n)
paths.append(prefix+'scheduler_control_commit_plan.json')
assert set(filter(None,git('diff','--cached','--name-only').splitlines()))<=set(paths)
generated=[x for x in paths if x.endswith(('.sass','.ptx'))]
normal=[x for x in paths if x not in generated]
subprocess.run(['git','add','--',*normal],cwd=repo,check=True)
# Exact owned text only: these small assembly fixtures are intentional review evidence.
if generated:subprocess.run(['git','add','-f','--',*generated],cwd=repo,check=True)
assert set(git('diff','--cached','--name-only').splitlines())<=set(paths)
subprocess.run(['git','diff','--cached','--check'],cwd=repo,check=True)
subprocess.run(['git','-c','user.name=sssaid3688','-c','user.email=2783410803@qq.com','commit','-m',
                'Audit B300 clock and NOP yield controls without importing trace cycles into FA'],cwd=repo,check=True)
r=dict(parent=m['parent'],commit=git('rev-parse','HEAD'),branch=git('branch','--show-current'),
       committed_paths=git('diff-tree','--no-commit-id','--name-only','-r','HEAD').splitlines(),
       tracked_status=git('status','--short','--untracked-files=no'))
(p/'scheduler_control_commit.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r,indent=2))
