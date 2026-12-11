"""Compact selected regular FA functions for local review; CPU only."""
import json,lzma,tarfile
from pathlib import Path
P=Path(__file__).resolve().parent
old=json.loads((P.parent/'ldred_model_20261127/binary_audit.json').read_text())['ldred32']['function']
out=P/'selected_probe_sass';assert not out.exists();out.mkdir()
for arm in ['native_overlay_off','native_publication_control','softmax_oneadd','softmax_bypass']:
    text=(P/'softmax_bypass_build'/f'{arm}.sass').read_text()
    parts=[]
    for part in text.split('Function :')[1:]:
        name=part.splitlines()[0].strip()
        if name==old or ('Sm100FmhaFwdMainloopTmaWarpspecializedMxfp8' in name and 'NoMask' in name and 'VariableLength' not in name):
            parts.append('Function :'+part)
    assert len(parts)==2
    (out/f'{arm}.sass').write_text('\n'.join(parts))
with tarfile.open(P/'selected_probe_sass.tar.xz','w:xz') as archive:
    archive.add(out,arcname=out.name)
print((P/'selected_probe_sass.tar.xz').stat().st_size)
