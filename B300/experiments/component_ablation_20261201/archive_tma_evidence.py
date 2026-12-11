"""Freeze all four TMA supply versions, raw captures and local helper closure."""
import ast,hashlib,json,tarfile
from pathlib import Path
P=Path(__file__).resolve().parent
dirs=('lp_1cta_tma_cpu_v1','lp_1cta_tma_sf32_cpu_v1','lp_1cta_tma_reuse_cpu_v1','lp_1cta_tma_reuse_unroll_v1')
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
base='lp_tma_supply_evidence_v1';archive=P/(base+'.tar.gz');assert not archive.exists()
files={}
for name in dirs:
    h=P/name;r=json.loads((h/'SUMMARY.json').read_text());assert r['status'].startswith('PASS') and r['binary_sha256']==sha(h/'tma_supply')
    files.update({f.relative_to(P).as_posix():f for f in h.rglob('*') if f.is_file() and '__pycache__' not in f.parts and f.suffix!='.pyc'})
for name in ('archive_tma_evidence.py','summarize_tma_supply.py','summarize_tma_reuse.py','prepare_tma_reuse2.py','prepare_tma_reuse_unroll.py','plot_tma_supply.py','TMA_SUPPLY_FINDINGS_20261202.md','LP_H40_FINDINGS_20261202.md','NEXT_TMA_SUPPLY_DESIGN.md'):
    f=P/name;assert f.is_file();files[name]=f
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
manifest=dict(status='FROZEN_ALL_FOUR_TMA_SUPPLY_VERSIONS',directories=dirs,
    files={n:dict(sha256=sha(f),bytes=f.stat().st_size) for n,f in sorted(files.items())},
    note='All raw reports, logs, excluded observations, first uncalibrated SF layout and runtime inner-loop control retained. Installed CUDA/CUTLASS/NCU tools not vendored; versions and CUTLASS pin recorded.')
mp=P/(base+'.manifest.json');assert not mp.exists();mp.write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
with tarfile.open(archive,'w:gz') as tar:
    tar.add(mp,arcname='manifest.json',recursive=False)
    for name,f in sorted(files.items()):tar.add(f,arcname=name,recursive=False)
record=dict(status='ARCHIVED',files=len(files),archive=str(archive),archive_sha256=sha(archive),bytes=archive.stat().st_size,manifest_sha256=sha(mp))
(P/(base+'.json')).write_text(json.dumps(record,indent=2)+'\n');print(json.dumps(record))
