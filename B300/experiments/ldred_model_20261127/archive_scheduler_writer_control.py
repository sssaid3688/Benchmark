"""Archive the finite writer experiment before normalizing any review text."""
from pathlib import Path
import hashlib, json, subprocess, tarfile
p = Path(__file__).resolve().parent
sha = lambda b: hashlib.sha256(b).hexdigest()
a = json.loads((p/'scheduler_writer_result_audit.json').read_text())
assert a['status'] == 'PASS' and a['ordinary_launches'] == 4680
out = p/'scheduler_writer_raw.tar.gz'
manifest = p/'scheduler_writer_raw_manifest.json'
assert not out.exists() and not manifest.exists()
files = {}
for pattern in ['scheduler_writer_*', 'scheduler_clock_trace_cs1_writer_*']:
    for f in p.glob(pattern):
        if f.is_file():
            files[f.name] = f
        elif f.is_dir():
            for g in f.iterdir():
                assert g.is_file()
                files[str(g.relative_to(p))] = g
for n in ['prepare_scheduler_writer_control.py','run_scheduler_writer_control.py',
          'audit_scheduler_writer_control.py','archive_scheduler_writer_control.py',
          'scheduler_clock_trace_cs1_nop4_y1.cubin','scheduler_clock_trace_cs1_nop4_y1.sass',
          'scheduler_nop_yield_static_audit.json','scheduler_clock_trace_driver.cpp',
          'run_ablation.py','ceiling_comparison.json']:
    files[n] = p/n
hashes = {n: sha(f.read_bytes()) for n,f in sorted(files.items())}
with tarfile.open(out,'w:gz') as tf:
    for n,f in sorted(files.items()):
        tf.add(f,arcname=n,recursive=False)
with tarfile.open(out,'r:gz') as tf:
    assert {m.name:sha(tf.extractfile(m).read()) for m in tf.getmembers()} == hashes
r = dict(parent=subprocess.check_output(['git','rev-parse','HEAD'],cwd=p,text=True).strip(),
         archive=out.name,bytes=out.stat().st_size,sha256=sha(out.read_bytes()),files=hashes,
         all_raw_entries_verified=True,
         gpu_apps=subprocess.check_output(['nvidia-smi','--query-compute-apps=pid,process_name','--format=csv,noheader'],text=True).strip())
assert r['parent'] == '5c967cd82be9898f3a154d14f5ddab0a13d3ce37'
manifest.write_text(json.dumps(r,indent=2)+'\n')
print(json.dumps({k:v for k,v in r.items() if k!='files'},indent=2))
print('FILES',len(files),flush=True)
