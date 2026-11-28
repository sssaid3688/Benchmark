"""Preserve all raw trace outputs and rejected static layout before normalization."""
from pathlib import Path
import hashlib,json,subprocess,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
assert json.loads((p/'scheduler_control_summary.json').read_text())['launches']==6240
out=p/'scheduler_control_raw.tar.gz';manifest=p/'scheduler_control_raw_manifest.json';assert not out.exists() and not manifest.exists()
files={}
for pattern in ['scheduler_clock*','scheduler_nop*','scheduler_trace_with_nop*','scheduler_yield*','scheduler_control_summary.json',
                'build_scheduler*','prepare_scheduler*','run_scheduler*','audit_scheduler*','check_clock_yield_redundancy.py',
                'summarize_scheduler_control.py','archive_scheduler_control.py']:
    for f in p.glob(pattern):
        if f.is_file():files[f.name]=f
        elif f.is_dir():
            for g in f.iterdir():
                assert g.is_file();files[str(g.relative_to(p))]=g
for n in ['dispatch_yield_candidate.py','pipeline_cycle_bound.py','dependency_model.py','sass_schedule.py','run_ablation.py',
          'ceiling_comparison.json']:
    files[n]=p/n
hashes={n:sha(f.read_bytes()) for n,f in sorted(files.items())}
with tarfile.open(out,'w:gz') as tf:
    for n,f in sorted(files.items()):tf.add(f,arcname=n,recursive=False)
with tarfile.open(out,'r:gz') as tf:assert {m.name:sha(tf.extractfile(m).read()) for m in tf.getmembers()}==hashes
r=dict(parent=subprocess.check_output(['git','rev-parse','HEAD'],cwd=p,text=True).strip(),
       archive=out.name,bytes=out.stat().st_size,sha256=sha(out.read_bytes()),files=hashes,all_raw_entries_verified=True,
       gpu_apps=subprocess.check_output(['nvidia-smi','--query-compute-apps=pid,process_name','--format=csv,noheader'],text=True).strip())
assert r['parent']=='7099e262765ff93f2c1aab44aae3cb134f445920'
manifest.write_text(json.dumps(r,indent=2)+'\n');print(json.dumps({k:v for k,v in r.items() if k!='files'},indent=2));print('FILES',len(files))
