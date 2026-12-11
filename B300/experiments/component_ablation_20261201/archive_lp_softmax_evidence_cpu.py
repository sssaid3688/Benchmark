"""Archive completed component evidence with immutable member hashes; no GPU."""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile

P=Path(__file__).resolve().parent
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--phase',choices=['gates','perf'],required=True)
    ap.add_argument('--output',type=Path,required=True)
    a=ap.parse_args();assert not a.output.exists() and not a.output.with_suffix(a.output.suffix+'.json').exists()
    directories=[];summary=[]
    for component in ['keep','exp68','packzero32']:
        for policy in ['skip','execute']:
            for phase,suffix,status in ([('smoke','smoke.json','PASS_SOFTMAX_COMPONENT_ARM_SMOKE'),
                ('identity','identity.json','PASS_EXACT_SOFTMAX_COMPONENT_LOADED_IDENTITY')] if a.phase=='gates' else
                [('perf','result.json','RECORDED_SHORT_SOFTMAX_COMPONENT_PERFORMANCE')]):
                for sequence in ([170100,510300] if phase=='perf' else [None]):
                    name=f'lp_softmax_component_{phase}_{component}_{policy}'+(f'_{sequence}' if sequence else '')+'_v1'
                    directory=P/name;result=json.loads((directory/suffix).read_text())
                    assert result['status']==status and result['component']==component and result['policy']==policy
                    if phase=='perf':assert result['sequence']==sequence
                    directories.append(directory)
                    summary.append(dict(directory=name,component=component,policy=policy,phase=phase,
                        sequence=result['sequence'],status=status,samples_ms=result.get('samples_ms'),
                        best_ms=result.get('best_ms'),eligible=result.get('eligible_for_observed_gap_comparison'),
                        numerically_correct_FA_claim=result.get('numerically_correct_FA_claim'),
                        quality_against_same_policy_keep=result.get('quality_against_same_policy_keep'),
                        finite=result.get('finite'),repeat_bitwise_equal=result.get('repeat_bitwise_equal'),
                        selected_source_matches_expected=result.get('selected_source_matches_expected'),
                        provenance=result['provenance']))
    files=sorted(p for d in directories for p in d.rglob('*') if p.is_file())
    members=[dict(path=p.relative_to(P).as_posix(),bytes=p.stat().st_size,sha256=sha(p)) for p in files]
    with tarfile.open(a.output,'w:gz') as tar:
        for p in files:tar.add(p,arcname=p.relative_to(P).as_posix(),recursive=False)
    for p,member in zip(files,members):assert p.stat().st_size==member['bytes'] and sha(p)==member['sha256']
    record=dict(status='CPU_ARCHIVE_COMPLETE_INPUTS_UNCHANGED',phase=a.phase,GPU_launches=0,
        archive=str(a.output),archive_bytes=a.output.stat().st_size,archive_sha256=sha(a.output),
        member_count=len(members),total_uncompressed_bytes=sum(x['bytes'] for x in members),members=members,results=summary)
    a.output.with_suffix(a.output.suffix+'.json').write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps({k:record[k] for k in ['status','archive_bytes','archive_sha256','member_count','total_uncompressed_bytes']}))

if __name__=='__main__':main()
