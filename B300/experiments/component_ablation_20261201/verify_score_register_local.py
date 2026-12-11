"""Validate archive SHA, every member, and existing upload-sensitive files."""
from pathlib import Path
import hashlib,json,shutil,tarfile
P=Path(__file__).resolve().parent;base='lp_score_register_evidence_v1';out=P/base
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
archive=P/(base+'.tar.gz');r=json.loads((P/(base+'.json')).read_text())
assert sha(archive)==r['archive_sha256']=='03f51d416d3ba9891bb70b083de4a9d24eac2b3104b40435fbaad3ec83ae38cd'
assert not out.exists();out.mkdir()
with tarfile.open(archive,'r:gz') as tar:
    for m in tar.getmembers():assert (out/m.name).resolve().is_relative_to(out.resolve()) and m.isfile()
    tar.extractall(out,filter='data')
assert sha(out/'manifest.json')==r['manifest_sha256']
manifest=json.loads((out/'manifest.json').read_text());assert len(manifest['files'])==r['files']==792
for name,m in manifest['files'].items():
    f=out/name;assert f.is_file() and f.stat().st_size==m['bytes'] and sha(f)==m['sha256'],name
for name in ['LP_H40_FINDINGS_20261202.md','NEXT_SCORE_LOAD_ISOLATION.md','plot_score_register.py','lp_score_register_common_v1/INTERPRETATION.md','lp_score_register_common_v1/figures/score_read_path.png','lp_score_register_common_v1/figures/score_read_path.svg']:
    assert sha(P/name)==manifest['files'][name]['sha256'],('upload_incomplete_or_different',name)
synced=[]
for name,m in manifest['files'].items():
    if name.startswith('support/'):continue
    f=P/name;assert f.resolve().is_relative_to(P.resolve());f.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(out/name,f);assert sha(f)==m['sha256'];synced.append(name)
status=dict(status='PASS_ALL_792_FILES_AND_LOCAL_EXPERIMENT_MATCH',files=792,synced=len(synced),archive_sha256=sha(archive),manifest_sha256=sha(out/'manifest.json'),upload_sensitive_files_match=True,directory=str(out))
(P/(base+'.local_verification.json')).write_text(json.dumps(status,indent=2)+'\n');print(json.dumps(status))
