"""Commit only owned experiment records; preserve unrelated workspace changes."""
from pathlib import Path
import hashlib,json,subprocess
P=Path(__file__).resolve().parent;ROOT=P.parents[2]
sha=lambda b:hashlib.sha256(b).hexdigest()
def git(*args):return subprocess.check_output(['git','-c','core.quotepath=false',*args],cwd=ROOT,text=True).rstrip('\n')
parent=git('rev-parse','HEAD');assert parent=='67dfc9befe3d6d68e3fef4b414ba6774fc7b5348'
assert json.loads((P/'loader_register_completion.json').read_text())['status']=='complete'
assert not (P/'whole_kernel_recovery_runs.json').exists(),'Updated user scope: no new recovery profiling'
raw=json.loads((P/'whole_kernel_controls_raw_manifest.json').read_text())
assert sha((P/raw['archive']).read_bytes())==raw['archive_sha256']
names=['build_loader_register_control.py','audit_loader_register_control.py','prepare_loader_schedule_control.py',
       'run_loader_register_control.py','summarize_loader_register_control.py','continue_whole_kernel_diagnostics.py',
       'summarize_whole_kernel_recovery.py','archive_whole_kernel_controls.py','commit_whole_kernel_controls.py',
       'LOADER_REGISTER_CONTROL.md','B300_MXFP8_FA_实验总结_20261128.md','experiment_summary_scope.json',
       'whole_kernel_controls_raw_manifest.json','whole_kernel_controls_raw.tar.xz']
names += [f.name for f in P.glob('loader_register_*.json')]
names += [f.name for f in P.glob('whole_kernel_recovery_*.json')]
names += ['loader_register_source_patch.diff']
names += [f.name for f in P.glob('whole_kernel_jitallowed_*.csv')]
names=sorted(set(names));assert all((P/n).is_file() for n in names)
prefix=P.relative_to(ROOT).as_posix()+'/'
files=[prefix+n for n in names]
hashes={n:sha((P/n).read_bytes()) for n in names}
staged=set(git('diff','--cached','--name-only').splitlines())
assert staged<=set(files),'Do not modify unrelated staging'
# Resume the known filename-quoting assertion failure without reset or restaging foreign paths.
for n in staged:
    if n!=prefix+'commit_whole_kernel_controls.py':
        assert sha(subprocess.check_output(['git','show',':'+n],cwd=ROOT))==hashes[n.removeprefix(prefix)]
def unrelated_status():
    return '\n'.join(line for line in git('status','--porcelain','--untracked-files=no').splitlines() if line[3:] not in files)
before=unrelated_status()
for n,h in json.loads((P/'loader_register_build_plan.json').read_text())['copied_source_sha256'].items():
    assert sha((ROOT/'B300/b200_blackwell_fmha_mxfp8'/n).read_bytes())==h
subprocess.run(['git','add','--',*files],cwd=ROOT,check=True)
assert set(git('diff','--cached','--name-only').splitlines())==set(files)
# The saved diff is literal evidence and includes original-source whitespace in context lines.
subprocess.run(['git','-c','core.whitespace=blank-at-eol,blank-at-eof,space-before-tab,cr-at-eol','diff','--cached','--check',
                '--','.',':(exclude)'+prefix+'loader_register_source_patch.diff'],cwd=ROOT,check=True)
subprocess.run(['git','-c','user.name=sssaid3688','-c','user.email=2783410803@qq.com','commit','-m',
                'Summarize FA performance experiments and loader register controls'],cwd=ROOT,check=True)
head=git('rev-parse','HEAD');assert git('rev-parse','HEAD^')==parent
for n,h in hashes.items():
    blob=subprocess.check_output(['git','show','HEAD:'+prefix+n],cwd=ROOT);assert sha(blob)==h
after=unrelated_status();assert after==before
result=dict(parent=parent,commit=head,branch=git('branch','--show-current'),files=hashes,
            unrelated_tracked_status_before=before,unrelated_tracked_status_after=after,
            production_source_unchanged=True,remote_push=False)
(P/'whole_kernel_controls_commit.json').write_text(json.dumps(result,indent=2)+'\n')
print('COMMITTED_VERIFIED',head,len(files),'tracked status',after)
