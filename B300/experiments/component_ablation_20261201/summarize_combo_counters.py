"""CPU-only incremental comparison of completed single-arm ordinary counters."""
import argparse
import hashlib
import json
from pathlib import Path

from run_combo_counters import ARM_NAMES,COMBOS,EXPECTED_INST,EXPECTED_OPS,INST,METRICS,OPS,forced_deltas,integer

def digest_group(row):
    return 'oneadd' if row['parent_arm']=='softmax_oneadd' else 'native_skip' if row['policy']=='skip' else 'native_valid'

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directories',nargs='+',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();assert not args.output.exists()
    rows=[];chains=[];sources=[];digests={}
    for directory in args.directories:
        complete=json.loads((directory/'complete.json').read_text())
        started=json.loads((directory/'started.json').read_text())
        assert complete['status'] in ['PASS','PASS_SINGLE_ARM'] and not (directory/'stopped.json').exists()
        assert complete['globaltimer'] is False and complete['SourceCounters'] is False
        assert started['plan']['metrics']==METRICS and started['plan']['b']==1 and started['plan']['h']==16 and started['plan']['q']==170100 and started['plan']['d']==128
        chains.append((started['manifest_sha256'],started['gate_sha256']))
        part=json.loads((directory/'runs.json').read_text())
        assert len(part)==complete['processes']
        for row in part:
            assert row['arm'] in ARM_NAMES and (row['parent_arm'],row['policy']) in COMBOS
            assert 1<=row['passes']<=5 and row['exact_module'] and row['diagnostic_duration_only']
            assert integer(row['metrics'][OPS])==EXPECTED_OPS and integer(row['metrics'][INST])==EXPECTED_INST
            assert set(row['metrics'])==set(METRICS)
            group=digest_group(row)
            if group in digests:assert row['digests']==digests[group],'Matched policy-group output differs across single-arm runs'
            else:digests[group]=row['digests']
            rows.append(row)
        sources.append(dict(path=str(directory.resolve()),runs_sha256=hashlib.sha256((directory/'runs.json').read_bytes()).hexdigest()))
    assert chains and all(chain==chains[0] for chain in chains),'Cannot merge different gates or binaries'
    assert len({row['arm'] for row in rows})==len(rows),'Duplicate arm: choose explicit separate comparisons'
    present={row['arm'] for row in rows};missing=[arm for arm in ARM_NAMES if arm not in present]
    result=dict(status='PASS_FIVE_ARMS' if not missing else 'PARTIAL_AVAILABLE_ARMS',GPU_launches=0,
                arms_present=sorted(present),arms_missing=missing,manifest_sha256=chains[0][0],gate_sha256=chains[0][1],
                all_observed_match_expected_mma_work=True,forced_policy_tmem_deltas=forced_deltas(rows),
                rows=rows,sources=sources,globaltimer=False,SourceCounters=False,
                limitation='Independent observed windows, not a common exclusive window. NCU durations are diagnostic, not clean performance. Preserve each telemetry/configuration record.')
    args.output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(status=result['status'],arms_present=result['arms_present'],arms_missing=missing,
                          output=str(args.output)),indent=2))

if __name__=='__main__':main()
