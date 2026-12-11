"""CPU archive: explicit experiment directories; hash omitted output payloads."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import tarfile

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=Path.cwd());p.add_argument('--paths',nargs='+',required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    root=a.root.resolve();assert not a.output.exists();files=[];excluded=[]
    seen=set()
    for name in a.paths:
        target=(root/name).resolve();assert target.is_relative_to(root) and target.exists()
        for f in (sorted(target.rglob('*')) if target.is_dir() else [target]):
            if not f.is_file() or '__pycache__' in f.parts or f.suffix=='.pyc':continue
            assert f.resolve().is_relative_to(root);rel=f.relative_to(root).as_posix()
            if rel in seen:continue
            seen.add(rel);h=hashlib.sha256()
            with f.open('rb') as stream:
                while block:=stream.read(8*1024*1024):h.update(block)
            row=dict(path=rel,bytes=f.stat().st_size,sha256=h.hexdigest())
            if f.suffix in ('.bf16','.nsys-rep'):
                row['reason']='Large output/raw NSYS trace remains remote; byte hash retained';excluded.append(row)
            else:files.append(row)
    m=dict(status='CPU_SOURCE_EXPERIMENT_SMALL_ARCHIVE',GPU_launches=0,files=files,excluded=excluded)
    data=(json.dumps(m,indent=2)+'\n').encode()
    with tarfile.open(a.output,'w:gz') as archive:
        info=tarfile.TarInfo('archive_manifest.json');info.size=len(data);archive.addfile(info,io.BytesIO(data))
        for row in files:archive.add(root/row['path'],arcname=row['path'],recursive=False)
    print(json.dumps(dict(output=str(a.output),bytes=a.output.stat().st_size,sha256=hashlib.sha256(a.output.read_bytes()).hexdigest(),included=len(files),excluded=len(excluded)),indent=2))

if __name__=='__main__':main()
