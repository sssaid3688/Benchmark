"""Verify and safely unpack the owned raw archive, including output subdirs."""
from pathlib import Path,PurePosixPath
import hashlib,json,tarfile
p=Path(__file__).resolve().parent
manifest=json.loads((p/'fp8_c_controls_raw_manifest.json').read_text())
archive=p/manifest['archive'];raw=archive.read_bytes()
assert len(raw)==manifest['bytes'] and hashlib.sha256(raw).hexdigest()==manifest['sha256']
expected={r['name']:r for r in manifest['files']};assert len(expected)==len(manifest['files'])
with tarfile.open(archive,'r:gz') as t:
    members=t.getmembers();assert len(members)==len(expected)
    for member in members:
        name=PurePosixPath(member.name)
        assert member.isfile() and not name.is_absolute() and '..' not in name.parts
        assert len(name.parts)<=2
        if len(name.parts)==2:
            assert name.parts[0].startswith(('fp8_c_rotation_','fp8_fma_duty_')) and name.parts[0].endswith('_outputs')
            assert name.suffix=='.bin'
        target=(p/str(name)).resolve();assert target.is_relative_to(p.resolve())
        b=t.extractfile(member).read();record=expected[member.name]
        assert len(b)==record['bytes'] and hashlib.sha256(b).hexdigest()==record['sha256']
        # Preserve previously canonicalized dependencies; raw bytes remain in
        # archive. Only extract current follow-up owned names.
        if member.name in ['fp8_overlap_pure.cubin','fp8_overlap_pure.sass',
                           'fp8_overlap_static_audit.json','fp8_overlap_probe.cu','run_ablation.py']:
            continue
        target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(b)
print('RAW_ARCHIVE_VERIFIED',len(expected),manifest['sha256'])
