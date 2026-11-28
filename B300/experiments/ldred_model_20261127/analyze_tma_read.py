"""Independent TMA read-tag floor; data-transfer completion is not timed."""
from pathlib import Path
import json,hashlib
p=Path(__file__).resolve().parent
base=json.loads((p/'tma_read_boundary_audit.json').read_text())
gaps=json.loads((p/'tma_read_gaps_audit.json').read_text())
summary=[];total_samples=0
for gap in (1,3,7):
    for mode in ('early','wait'):
        stem='tma_read_'+(f'gap{gap}_' if gap!=1 else '')+mode
        record=base['variants'][mode] if gap==1 else gaps[stem]
        assert hashlib.sha256((p/stem).read_bytes()).hexdigest()==record['sha256']
        runtime=Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8')/('b300_fa_'+stem)
        assert hashlib.sha256(runtime.read_bytes()).hexdigest()==record['sha256']
        rows=json.loads((p/(stem+'_try0.results.json')).read_text())
        telemetry=[json.loads(s) for s in (p/(stem+'_try0.telemetry.jsonl')).read_text().splitlines()]
        assert telemetry and all(not r.get('foreign') for r in telemetry)
        assert len(rows)==12 and len({(r['sweep'],r['bytes'],r['multicast'],r['rank']) for r in rows})==12
        for r in rows:
            assert r['samples']==1180 and sum(r['counts'].values())==1180 and not r['smoke']
            total_samples+=r['samples']
            expected=gap+(2 if mode=='early' else 13+r['multicast'])
            assert r['min']==expected
            if mode=='early':assert r['max']==expected
            summary.append(dict(stem=stem,gap=gap,mode=mode,**r))
result=dict(status='PASS conditional minimum read-tag boundary; NOT TMA data-completion latency',
    plain_operand_read_cycles=13,multicast_operand_read_cycles=14,
    full_fa_timing_used=False,independent_result_rows=len(summary),samples=total_samples,
    validated_full_launches=6*6*20,warms_per_case=10,measured_launches_per_case=10,
    paired_arms_differ_only_in_end_clock_wait_bit=True,start_gap_holdouts=[3,7],
    no_ptx_fallback=True,runtime_copy_hashes_match=True,foreign_gpu_processes=[],
    scope='Isolated elected lane, 2CTA/512 threads, 179632 bytes shared, plain 256/8192 B or multicast 256 B 4D UINT8 unswizzled boxes',
    limitations=['Minimum conditional boundary, not average queueing or contention delay',
        'Clock spans include the selected start stall; subtracting it leaves the reported floor',
        'Every launch validates all data bytes and barrier parity AFTER a separate completion wait',
        'Completion wait is OUTSIDE the measured interval; no TMA data-ready latency obtained',
        'Native FA descriptor layout, scale-factor box and outstanding requests differ',
        'Only executable/native binary identity audited, not GPU-memory SASS or dynamic instruction counts',
        'No NCU software instrumentation used'],rows=summary)
(p/'tma_read_result_model.json').write_text(json.dumps(result,indent=2))
print('TMA_READ_MODEL_PASS',len(summary),total_samples,'samples; plain13 multicast14 conditional cycles')
