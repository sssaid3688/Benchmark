"""Freeze successful and rejected score-load controls, including raw captures."""
import ast,hashlib,json,tarfile
from pathlib import Path
P=Path(__file__).resolve().parent;R=Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')
sha=lambda f:hashlib.sha256(f.read_bytes()).hexdigest()
base='lp_score_register_evidence_v1';archive=P/(base+'.tar.gz');assert not archive.exists()
dirs=('lp_score_register_cpu_v1','lp_score_register_common_v1');h=P/dirs[1]
assert json.loads((h/'SUMMARY.json').read_text())['status']=='PASS_COMMON_SCORE_LOAD_MATCHED_RESULTS'
assert json.loads((h/'mode_flow.json').read_text())['status']=='PASS_UNIFORM_MODE_CONTROL_FLOW'
assert all(x['admitted'] for x in json.loads((h/'observation_review.json').read_text())['rows'])
assert json.loads((P/dirs[0]/'REJECTION.json').read_text())['status']=='REJECTED_FOR_PERFORMANCE_DUE_TO_SPILL'
files={}
for name in dirs:
    files.update({f.relative_to(P).as_posix():f for f in (P/name).rglob('*') if f.is_file() and '__pycache__' not in f.parts and f.suffix!='.pyc'})
for name in ('archive_score_register_evidence.py','plot_score_register.py','LP_H40_FINDINGS_20261202.md','NEXT_SCORE_LOAD_ISOLATION.md','lp_source_guard_artifacts_v1/manifest.json'):
    f=P/name;assert f.is_file();files[name]=f
pm=json.loads((P/'lp_source_guard_artifacts_v1/manifest.json').read_text())
pw=Path(pm['parents']['oneadd_keep_loads']['worker_json']);assert pw.is_file();files['support/parent_oneadd_worker.json']=pw
parent=P/'lp_oneadd_source_overlay_v1'
for f in parent.rglob('*'):
    if f.is_file() and '__pycache__' not in f.parts and f.suffix!='.pyc':files['support/'+f.relative_to(P).as_posix()]=f
f=R/'comparison_b300/bench_lpfa4.py';assert f.is_file();files['support/lp_repo/comparison_b300/bench_lpfa4.py']=f
roots=[P,P.parent/'ldred_model_20261127',P/'lp_timeline_rowsum_cpu_v1']
queue=[f for f in files.values() if f.suffix=='.py'];seen=set()
while queue:
    f=queue.pop()
    if f in seen:continue
    seen.add(f)
    for node in ast.walk(ast.parse(f.read_text(encoding='utf-8-sig'))):
        names=[x.name.split('.')[0] for x in node.names] if isinstance(node,ast.Import) else [node.module.split('.')[0]] if isinstance(node,ast.ImportFrom) and node.module and not node.level else []
        for name in names:
            for root in [f.parent]+roots:
                dep=root/(name+'.py')
                if dep.is_file():
                    if dep not in files.values():files[f'support/{root.name}/{dep.name}']=dep
                    queue.append(dep);break
manifest=dict(status='FROZEN_SCORE_REGISTER_AND_REJECTED_SPILL_CONTROLS',directories=dirs,
    files={name:dict(sha256=sha(f),bytes=f.stat().st_size) for name,f in sorted(files.items())},
    note='Includes all raw NCU/NSYS reports, actual cubins, worker records, source overlays, source provenance, rejected spill attempt and local helper import closure. CUDA/CUTLASS/Python installed dependencies are not vendored; worker metadata retains versions. Diagnostic arithmetic is not correct FA.')
mp=P/(base+'.manifest.json');assert not mp.exists();mp.write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
with tarfile.open(archive,'w:gz') as tar:
    tar.add(mp,arcname='manifest.json',recursive=False)
    for name,f in sorted(files.items()):tar.add(f,arcname=name,recursive=False)
record=dict(status='ARCHIVED',files=len(files),archive=str(archive),archive_sha256=sha(archive),bytes=archive.stat().st_size,manifest_sha256=sha(mp))
(P/(base+'.json')).write_text(json.dumps(record,indent=2)+'\n');print(json.dumps(record),flush=True)
