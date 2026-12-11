"""Freeze completed probe evidence; retain large native NSYS reports remotely."""
import json
from pathlib import Path
import tarfile
from run_worker import HERE,P,sha,save

def main():
    summary=json.loads((HERE/'SUMMARY.json').read_text())
    assert summary['status']=='PASS_BOTH_SHAPES_ALL_FOUR_PARENTS_MATCHED_PROBE_EVIDENCE'
    out=P/'lp_mma_probe_v3_evidence_v1.tar.gz';assert not out.exists()
    included=[];excluded=[]
    for f in sorted(HERE.rglob('*')):
        if not f.is_file() or '__pycache__' in f.parts or f.suffix=='.pyc' or f.name=='evidence_manifest.json':continue
        assert not f.is_symlink()
        item=dict(path=f.relative_to(HERE).as_posix(),bytes=f.stat().st_size,sha256=sha(f))
        (excluded if f.suffix=='.nsys-rep' else included).append(item)
    assert len(excluded)==32
    manifest=dict(files=included,excluded_remote_retained=excluded,summary_sha256=sha(HERE/'SUMMARY.json'),
                  all_32_captures_complete=True,remote_base=str(HERE),no_clock_or_external_process_changes=True)
    save(HERE/'evidence_manifest.json',manifest)
    with tarfile.open(out,'w:gz') as t:
        t.add(HERE/'evidence_manifest.json',arcname='evidence_manifest.json')
        for row in included:
            f=HERE/row['path'];assert f.stat().st_size==row['bytes'] and sha(f)==row['sha256']
            t.add(f,arcname=row['path'])
    print(json.dumps(dict(archive=str(out),bytes=out.stat().st_size,sha256=sha(out),files=len(included),raw_reports_retained=len(excluded)),indent=2))

if __name__=='__main__':main()
