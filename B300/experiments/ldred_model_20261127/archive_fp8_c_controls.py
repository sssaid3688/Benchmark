"""Preserve original bytes before any text normalization; never overwrite."""
from pathlib import Path
import hashlib,json,tarfile
p=Path(__file__).resolve().parent
archive=p/'fp8_c_controls_raw.tar.gz'
manifest=p/'fp8_c_controls_raw_manifest.json'
assert not archive.exists() and not manifest.exists()
paths=set()
for pattern in ['fp8_c_rotation*','fp8_fma_duty*','prepare_fp8_c_rotation*.py',
                'prepare_fp8_fma_duty.py','run_fp8_c_rotation.py','run_fp8_fma_duty.py',
                'analyze_fp8_c_rotation.py','analyze_fp8_fma_duty.py',
                'archive_fp8_c_controls.py']:
    for f in p.glob(pattern):
        if f.is_file():paths.add(f)
        elif f.is_dir():
            assert f.name.endswith('_outputs')
            for child in f.iterdir():
                assert child.is_file() and child.suffix=='.bin'
                paths.add(child)
for name in ['fp8_overlap_pure.cubin','fp8_overlap_pure.sass',
             'fp8_overlap_static_audit.json','fp8_overlap_probe.cu','run_ablation.py']:
    paths.add(p/name)
records=[]
with tarfile.open(archive,'w:gz') as t:
    for f in sorted(paths):
        assert f.is_file() and not f.is_symlink()
        name=f.relative_to(p).as_posix();b=f.read_bytes()
        records.append(dict(name=name,bytes=len(b),sha256=hashlib.sha256(b).hexdigest()))
        t.add(f,arcname=name,recursive=False)
result=dict(archive=archive.name,bytes=archive.stat().st_size,
    sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),files=records,
    byte_preserving=True,pre_normalization=True)
manifest.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k!='files'}),len(records))
