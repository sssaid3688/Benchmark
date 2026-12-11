"""Archive completed first-stage evidence without touching ongoing series."""
import hashlib,json,tarfile,time
from pathlib import Path
P=Path(__file__).resolve().parent
for f in ['pilot_complete.json','corr_policy_complete.json','allhw_complete.json','exp_complete.json','timeline_complete.json','max_p_complete.json']:
    assert (P/f).exists(),f
dest=P/'stage1_complete_evidence.tar.xz';manifest=P/'stage1_archive_manifest.json'
assert not dest.exists() and not manifest.exists()
prefixes=('pilot_','corr_policy_','allhw_','exp_','timeline_','max_p_')
files={p.name:p for p in P.iterdir() if p.is_file() and (p.name.startswith(prefixes) or p.suffix in ['.py','.md'])}
for name in ['allhw_exp_build_v2','timeline_build','timeline_overlay']:
    for f in (P/name).rglob('*'):
        if f.is_file():files[str(f.relative_to(P))]=f
for a in json.loads((P/'allhw_exp_build_v2/build_manifest.json').read_text())['arms']:
    files['executables/allhw_'+a['arm']]=Path(a['executable'])
for a in json.loads((P/'timeline_build/build_manifest.json').read_text())['arms']:
    files['executables/timeline_'+a['arm']]=Path(a['executable'])
rows=[dict(path=name,size=f.stat().st_size,sha256=hashlib.sha256(f.read_bytes()).hexdigest()) for name,f in sorted(files.items())]
manifest.write_text(json.dumps(dict(stage='completed_first_stage',time=time.time(),files=rows),indent=2)+'\n')
print('ARCHIVING',len(rows),'files',sum(x['size'] for x in rows),'bytes',flush=True)
with tarfile.open(dest,'w:xz',preset=6) as archive:
    for name,f in sorted(files.items()):archive.add(f,arcname=name,recursive=False)
    archive.add(manifest,arcname=manifest.name)
digest=hashlib.sha256(dest.read_bytes()).hexdigest()
(P/'stage1_archive_sha256.json').write_text(json.dumps(dict(filename=dest.name,sha256=digest,size=dest.stat().st_size),indent=2)+'\n')
print('ARCHIVE_DONE',dest.stat().st_size,digest,flush=True)
