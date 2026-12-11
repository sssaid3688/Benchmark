"""Freeze complete independent MMA/SF evidence without editing captured results."""
from pathlib import Path
import hashlib,json,tarfile
P=Path(__file__).resolve().parent
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
dirs=('lp_1cta_supply_cpu_v1','lp_1cta_sf_cpu_v1','lp_1cta_sf_destination_v1')
files=[]
for name in dirs:
    h=P/name;s=json.loads((h/'SUMMARY.json').read_text());assert s['status'].startswith('PASS')
    assert s['binary_sha256']==sha(h/'mma_supply')
    for f in sorted(h.rglob('*')):
        if f.is_file() and '__pycache__' not in f.parts:files.append(f)
for n in ('archive_supply_evidence.py','review_supply_cfg.py','summarize_sf_supply.py','prepare_1cta_sf_supply.py','prepare_1cta_sf_destination.py',
          'plot_sf_supply.py','SUPPLY_FINDINGS_20261202.md','NEXT_TMA_SUPPLY_DESIGN.md','LP_H40_FINDINGS_20261202.md',
          'prepare_recompiled_corr_policy.py','prepare_ordinary_counter_run.py','idle_resident_monitor.py','run_keep_score_load_nop.py'):
    f=P/n;assert f.is_file();files.append(f)
manifest=P/'lp_supply_evidence_v1_manifest.json';archive=P/'lp_supply_evidence_v1.tar.gz'
assert not archive.exists() and not manifest.exists()
external=P.parent/'ldred_model_20261127/run_ablation.py';assert external.is_file()
entries=[(f,f.relative_to(P).as_posix()) for f in sorted(files)]+[(external,'support/ldred_model_20261127/run_ablation.py')]
record=dict(status='FROZEN_COMPLETE_SINGLE_CTA_SUPPLY_EVIDENCE',directories=dirs,
    files=[dict(path=name,bytes=f.stat().st_size,sha256=sha(f),source=str(f)) for f,name in entries],
    caveat='Original run eligibility labels and all raw samples retained. NCU files validate work/code; formal matrix clock64 intervals are the service performance evidence.')
manifest.write_text(json.dumps(record,indent=2)+'\n')
with tarfile.open(archive,'w:gz') as t:
    for f,name in entries:t.add(f,arcname=name,recursive=False)
    t.add(manifest,arcname=manifest.name,recursive=False)
print(json.dumps(dict(archive=str(archive),bytes=archive.stat().st_size,sha256=sha(archive),files=len(entries),manifest_sha256=sha(manifest)),indent=2))
