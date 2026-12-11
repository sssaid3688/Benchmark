"""Archive finished LP batches and verify arithmetic, without querying a GPU."""
import argparse
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
import tarfile

P=Path(__file__).resolve().parent
BATCHES=['lp_short_default_170100_v1','lp_short_default_510300_v1',
         'lp_short_broadcast_170100_v1','lp_short_broadcast_510300_v1']

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    assert not args.output.exists(),'Archive must be fresh'
    gate_path=P/'lp_accuracy_opportunistic_v1/accuracy.json'
    gate=json.loads(gate_path.read_text());assert gate['status']=='PASS'
    records=[];files=[]
    for name in BATCHES:
        directory=P/name
        result=json.loads((directory/'result.json').read_text())
        run=json.loads((directory/'run.json').read_text())
        summary=json.loads((directory/'kernel_summary.json').read_text())
        assert result['status']=='SHORT_BATCH_RECORDED'
        assert run['status']=='CAPTURE_COMPLETE_NEEDS_KERNEL_COUNT_AUDIT'
        assert summary['status']=='PASS_SINGLE_MAIN_KERNEL'
        assert run['post_capture_last_output_finite']
        assert run['driver_sha256']==gate['driver_sha256'] and run['input']==gate['input']
        assert run['accuracy_gate']['sha256']==sha(gate_path)
        assert result['samples_ms']==summary['samples_ms']
        assert len(result['samples_ms'])==run['captured_forward_calls']==len(summary['all_kernel_records'])
        q=run['sequence'];config=run['input']
        flops=4*config['batch']*config['heads']*q*q*config['dim']
        recomputed=Decimal(flops)/(Decimal(str(min(result['samples_ms'])))*Decimal(10**9))
        assert abs(recomputed-Decimal(str(result['best_tflops'])))<Decimal('0.00000001')
        assert flops==run['effective_flops']
        records.append(dict(batch=name,shape=[config['batch'],config['heads'],q,config['dim']],
                            effective_flops=flops,samples_ms=result['samples_ms'],best_tflops_decimal=str(recomputed),
                            reported_best_tflops=result['best_tflops'],arithmetic='PASS',
                            input=run['input'],driver_sha256=run['driver_sha256'],
                            assessment_schema=result['assessment'].get('schema_version')))
        for required in ['capture.nsys-rep','capture.sqlite','run.log','telemetry.jsonl','capture_events.jsonl']:
            assert (directory/required).is_file(),f'Missing raw evidence: {name}/{required}'
        files += sorted(path for path in directory.iterdir() if path.is_file())
    files += sorted(path for path in gate_path.parent.iterdir() if path.is_file())
    file_rows=[dict(path=path.relative_to(P).as_posix(),bytes=path.stat().st_size,sha256=sha(path)) for path in files]
    manifest=dict(status='PASS_CPU_ARCHIVE_AND_FORMULA_AUDIT',GPU_launches=0,
                  formula='4*B*H*S*S*D / best_ms / 1e9',batches=records,files=file_rows,
                  source_total_bytes=sum(row['bytes'] for row in file_rows),file_count=len(file_rows),
                  input_equivalence='Small accuracy arms share the same quantized tensor objects. Large separate-process arms use matching seed=0, normal BF16 generation and RCEIL settings; no full payload hash was collected.')
    encoded=(json.dumps(manifest,indent=2)+'\n').encode()
    with tarfile.open(args.output,'w:gz') as archive:
        info=tarfile.TarInfo('MANIFEST.json');info.size=len(encoded);archive.addfile(info,io.BytesIO(encoded))
        for path in files:archive.add(path,arcname=path.relative_to(P).as_posix(),recursive=False)
    report=dict(status=manifest['status'],path=str(args.output),bytes=args.output.stat().st_size,
                sha256=sha(args.output),source_total_bytes=manifest['source_total_bytes'],file_count=len(files),
                arithmetic=[dict(batch=row['batch'],effective_flops=row['effective_flops'],best_tflops_decimal=row['best_tflops_decimal']) for row in records])
    args.output.with_suffix(args.output.suffix+'.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))

if __name__=='__main__':main()
