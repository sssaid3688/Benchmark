"""Read-only archive of six completed LP component counter runs."""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile

P=Path(__file__).resolve().parent
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--output',type=Path,required=True)
    a=ap.parse_args();assert not a.output.exists() and not a.output.with_suffix(a.output.suffix+'.json').exists()
    directories=[];results=[]
    for component in ['keep','exp68','packzero32']:
        for sequence in [170100,510300]:
            d=P/f'lp_softmax_component_ncu_{component}_skip_{sequence}_v1'
            r=json.loads((d/'result.json').read_text())
            assert r['status']=='RECORDED_EXACT_SOFTMAX_COMPONENT_COUNTERS'
            assert r['plan']['component']==component and r['plan']['policy']=='skip' and r['plan']['shape']==[1,40,sequence,128]
            assert r['exact_loaded_function_verified'] and r['selected_source_matches_expected']
            assert r['duration_unit_validation']['raw_unit'] in ['ns','nsecond']
            directories.append(d);results.append(dict(directory=d.name,result=r))
    files=sorted(f for d in directories for f in d.rglob('*') if f.is_file())
    members=[dict(path=f.relative_to(P).as_posix(),bytes=f.stat().st_size,sha256=sha(f)) for f in files]
    with tarfile.open(a.output,'w:gz') as tar:
        for f in files:tar.add(f,arcname=f.relative_to(P).as_posix(),recursive=False)
    for f,m in zip(files,members):assert f.stat().st_size==m['bytes'] and sha(f)==m['sha256']
    result=dict(status='CPU_COUNTER_ARCHIVE_COMPLETE_INPUTS_UNCHANGED',GPU_launches=0,
        archive_bytes=a.output.stat().st_size,archive_sha256=sha(a.output),member_count=len(members),
        total_uncompressed_bytes=sum(m['bytes'] for m in members),members=members,results=results)
    a.output.with_suffix(a.output.suffix+'.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ['status','archive_bytes','archive_sha256','member_count','total_uncompressed_bytes']}))

if __name__=='__main__':main()
