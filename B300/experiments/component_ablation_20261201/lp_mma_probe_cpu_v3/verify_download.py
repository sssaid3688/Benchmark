"""Extract to a new evidence folder only after archive SHA and path validation."""
import argparse
import hashlib
import json
from pathlib import Path,PurePosixPath
import shutil
import tarfile

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser();ap.add_argument('sha256');a=ap.parse_args()
    h=Path(__file__).resolve().parent;arc=h.parent/'lp_mma_probe_v3_evidence_v1.tar.gz';dest=h/'evidence_v1'
    assert sha(arc)==a.sha256 and not dest.exists()
    with tarfile.open(arc,'r:gz') as t:
        for m in t.getmembers():
            p=PurePosixPath(m.name)
            assert not p.is_absolute() and '..' not in p.parts and ':' not in m.name and '\\' not in m.name
            assert m.isfile() or m.isdir()
        dest.mkdir();t.extractall(dest,filter='data')
    manifest=json.loads((dest/'evidence_manifest.json').read_text(encoding='utf-8'))
    for row in manifest['files']:
        p=(dest/row['path']).resolve();assert p.is_relative_to(dest)
        assert p.stat().st_size==row['bytes'] and sha(p)==row['sha256']
    for name in ('SUMMARY.json','RESULTS.md'):
        if (h/name).exists():assert sha(h/name)==sha(dest/name)
        else:shutil.copy2(dest/name,h/name)
    # Independently compare the actual generated source content, ignoring only
    # manifest parent absolute paths, which differ between Windows and Linux.
    local=json.loads((h/'overlay_v1/manifest.json').read_text(encoding='utf-8'))
    remote=json.loads((dest/'overlay_v1/manifest.json').read_text(encoding='utf-8'))
    assert all(local['arms'][arm]['files']==remote['arms'][arm]['files'] for arm in local['arms'])
    result=dict(status='PASS_LOCAL_ARCHIVE_AND_EVERY_FILE_HASH',sha256=a.sha256,bytes=arc.stat().st_size,
                files=len(manifest['files']),remote_reports=len(manifest['excluded_remote_retained']),
                local_and_remote_generated_sources_identical=True)
    (h/'local_verification.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result))

if __name__=='__main__':main()
