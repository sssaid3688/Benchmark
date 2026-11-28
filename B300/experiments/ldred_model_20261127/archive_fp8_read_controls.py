"""Preserve original experiment bytes before canonical text normalization."""
from pathlib import Path
import hashlib, json, tarfile
p = Path(__file__).resolve().parent
archive = p / 'fp8_read_controls_raw.tar.gz'
manifest = p / 'fp8_read_controls_raw_manifest.json'
assert not archive.exists() and not manifest.exists()
paths = set()
patterns = ['fp8_read_*', 'ncu_fp8_read_*', 'prepare_fp8_read*.py', 'run_fp8_read*.py',
            'analyze_fp8_read_controls.py', 'profile_fp8_read_controls.py',
            'audit_fp8_read_hardware.py', 'archive_fp8_read*.py']
for pattern in patterns:
    for f in p.glob(pattern):
        if f.name in ('fp8_read_controls_rz_on.cubin', 'fp8_read_controls_rz_on.sass'):
            continue  # Invalid encoding retained inside the rejected-preparation archive.
        if f.is_file():
            paths.add(f)
        elif f.is_dir():
            assert f.name.endswith('_outputs')
            for child in f.iterdir():
                assert child.is_file() and child.suffix == '.bin'
                paths.add(child)
dependencies = ['fp8_overlap_pure.cubin', 'fp8_overlap_pure.sass', 'fp8_overlap_static_audit.json',
                'fp8_overlap_probe.cu', 'fp8_fma_duty_driver', 'fp8_fma_duty_driver.cu', 'run_ablation.py']
paths.update(p / n for n in dependencies)
records = []
with tarfile.open(archive, 'w:gz') as t:
    for f in sorted(paths):
        assert f.is_file() and not f.is_symlink()
        b = f.read_bytes(); name = f.relative_to(p).as_posix()
        records.append(dict(name=name, bytes=len(b), sha256=hashlib.sha256(b).hexdigest()))
        t.add(f, arcname=name, recursive=False)
result = dict(archive=archive.name, bytes=archive.stat().st_size,
              sha256=hashlib.sha256(archive.read_bytes()).hexdigest(), files=records,
              dependencies=dependencies, byte_preserving=True, pre_normalization=True)
manifest.write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps({k:v for k,v in result.items() if k not in ('files','dependencies')}), len(records))
