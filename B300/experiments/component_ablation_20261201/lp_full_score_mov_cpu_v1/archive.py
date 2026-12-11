"""Freeze all current experiment files, raw reports and imported local helpers."""
import ast,hashlib,json,tarfile
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
base='lp_full_score_mov_evidence_v1';out=P/(base+'.tar.gz');assert not out.exists()
files={f'{H.name}/{f.relative_to(H).as_posix()}':f for f in H.rglob('*') if f.is_file() and '__pycache__' not in f.parts and f.suffix!='.pyc'}
roots=[P,P.parent/'ldred_model_20261127'];queue=[f for f in files.values() if f.suffix=='.py'];seen=set()
while queue:
    f=queue.pop()
    if f in seen:continue
    seen.add(f)
    for node in ast.walk(ast.parse(f.read_text(encoding='utf-8-sig'))):
        names=[x.name.split('.')[0] for x in node.names] if isinstance(node,ast.Import) else [node.module.split('.')[0]] if isinstance(node,ast.ImportFrom) and node.module and not node.level else []
        for name in names:
            for root in roots:
                dep=root/(name+'.py')
                if dep.is_file():files[f'support/{root.name}/{dep.name}']=dep;queue.append(dep);break
bench=Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201/comparison_b300/bench_lpfa4.py')
files['support/comparison_b300/bench_lpfa4.py']=bench
manifest=dict(status='FROZEN_ALL_EXPERIMENT_FILES',files={n:dict(sha256=sha(f),bytes=f.stat().st_size) for n,f in sorted(files.items())},
    omitted='Only __pycache__ and .pyc; no raw NSYS/NCU report omitted. External installed CUDA/PyTorch/CUTLASS toolchains are recorded in worker metadata, not vendored.')
mp=P/(base+'.manifest.json');mp.write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
with tarfile.open(out,'w:gz') as tar:
    tar.add(mp,arcname='manifest.json',recursive=False)
    for name,f in sorted(files.items()):tar.add(f,arcname=name,recursive=False)
record=dict(status='ARCHIVED',files=len(files),archive=str(out),archive_sha256=sha(out),bytes=out.stat().st_size,manifest_sha256=sha(mp))
(P/(base+'.json')).write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8');print(json.dumps(record))
