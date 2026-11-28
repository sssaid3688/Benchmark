"""Preserve every independent grid-scaling raw input/output before canonicalization."""
from pathlib import Path
import hashlib,json,subprocess,tarfile
p=Path(__file__).resolve().parent
sha=lambda b:hashlib.sha256(b).hexdigest()
a=json.loads((p/'mma_grid_sustained_result_audit.json').read_text())
assert a['ordinary_launches']==80 and a['status']=='ALL OUTPUTS AND RECORDS PASS'
archive=p/'mma_grid_load_raw.tar.gz';manifest=p/'mma_grid_load_raw_manifest.json'
assert not archive.exists() and not manifest.exists()
files={}
for f in list(p.glob('mma_grid_sustained*'))+list(p.glob('mma_grid_stress*')):
    if f.is_file():files[f.name]=f
    elif f.is_dir():
        for g in f.iterdir():
            assert g.is_file();files[str(g.relative_to(p))]=g
for n in ['prepare_mma_grid_stress.py','run_mma_grid_stress.py','audit_mma_grid_stress.py',
          'prepare_mma_grid_sustained.py','run_mma_grid_sustained.py','audit_mma_grid_sustained.py',
          'archive_mma_grid_load.py','run_ablation.py','mma_grid_scale_static_audit.json','mma_grid_scale_summary.json']:
    files[n]=p/n
hashes={n:sha(f.read_bytes()) for n,f in sorted(files.items())}
with tarfile.open(archive,'w:gz') as tf:
    for n,f in sorted(files.items()):tf.add(f,arcname=n,recursive=False)
with tarfile.open(archive,'r:gz') as tf:
    assert {e.name:sha(tf.extractfile(e).read()) for e in tf.getmembers()}==hashes
r=dict(parent=subprocess.check_output(['git','rev-parse','HEAD'],cwd=p,text=True).strip(),
       archive=archive.name,bytes=archive.stat().st_size,sha256=sha(archive.read_bytes()),files=hashes,
       all_raw_entries_verified=True,
       gpu_apps=subprocess.check_output(['nvidia-smi','--query-compute-apps=pid,process_name','--format=csv,noheader'],text=True).strip())
assert r['parent']=='ed99c85d1821aa2b965f3ef017209e79348b172a'
manifest.write_text(json.dumps(r,indent=2)+'\n')
print(json.dumps({k:v for k,v in r.items() if k!='files'},indent=2));print('FILES',len(files))
