"""H40 four-combination validation and independent short NSYS batches.

Default CPU plan only. No edits to kernels, H16 evidence, clocks, or loaded
module checks. Accuracy covers both O policies for one parent. Performance
runs one parent/policy/sequence with exactly ten warmups and two main launches.
"""
import argparse
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys

from run_combo_counters import check_gates
from run_recompiled_corr_policy import diagnostics
from run_softmax_bypass import fnv1a, output_digest, uniform_oracle
from run_own_h40_opportunistic import monitored

P=Path(__file__).resolve().parent
PARENTS=('native_publication_control','softmax_oneadd')
POLICIES=('skip','execute')
SHAPES=(170100,510300)
SMOKE_Q=(129,8193)


def sha(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path,data):path.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')


def command(exe,h,q,verify=False,export=False):
    return [str(exe),'--b=1',f'--h={h}',f'--q={q}',f'--k={q}','--d=128','--mask=no',
        '--tensor_ring_buffers=1','--warmup_iterations='+('0' if verify or export else '10'),
        '--iterations='+('1' if verify or export else '2')]+(['--verify'] if verify else [])


def digest(text,h,q):
    d=output_digest(text)
    assert d['O']['bytes']==h*q*128*2 and d['LSE']['bytes']==h*q*4, 'Wrong shape/head count in O/LSE payload'
    return d


def numeric(text,parent,policy,h,q):
    data=diagnostics(text)
    golden=parent==PARENTS[0] and policy=='execute'
    if golden:assert data['application_exit']==0 and data['passed_O'] and data['passed_LSE'], 'Native execute H40 FA golden failed'
    return dict(parent_arm=parent,policy=policy,h=h,q=q,b=1,d=128,normal_FA_golden_required=golden,
        digests=digest(text,h,q),**data)


def artifacts(args):
    """CPU SHA/SASS checks plus existing exact loaded-module identity gates."""
    from prepare_allhw_exp import sass_sections,function_summary
    matrix=json.loads(args.matrix_manifest.read_text());base=json.loads(args.base_manifest.read_text())
    assert matrix['status']=='STATIC_PREDICATE_PATCH_PASS_RUNTIME_PENDING'
    assert base['status'].startswith('COMPILED_ONLY_STATIC_ROLE_COUNTS_PASS')
    assert matrix['build_manifest_sha256']==sha(args.base_manifest)
    base_arms={r['arm']:r for r in base['arms']}
    base_hashes={n:r['executable_sha256'] for n,r in base_arms.items()}
    base_gates={}
    for phase in ('smoke','oracle'):
        file=args.base_runs_dir/(phase+'.complete.json');gate=json.loads(file.read_text())
        assert gate['status']=='PASS' and gate['binary_sha256']==base_hashes
        base_gates[phase]=sha(file)
    oracle=json.loads((args.base_runs_dir/'oracle.complete.json').read_text())
    for q in (129,257,8193):
        found=[r for r in oracle['results'] if r['arm']=='softmax_oneadd' and r['q']==q]
        assert len(found)==1 and found[0]['oracle_status']=='PASS'
    reference=json.loads((args.old_dir/'binary_audit.json').read_text())['ldred32']['function']
    texts={};variants={}
    for row in matrix['variants']:
        assert row['original_sha256']==base_hashes[row['parent_arm']]
        assert sha(row['executable'])==row['sha256']
        assert all(row[k] for k in ('unselected_functions_unchanged','all_other_file_bytes_identical',
            'embedded_ptx_identical','resources_identical','controls_identical'))
        entry=row['functions'][reference];path=args.matrix_manifest.parent/entry['text_filename']
        assert sha(path)==entry['text_sha256'] and path.stat().st_size==entry['bytes']
        texts[row['arm']]=path.read_bytes();variants[row['parent_arm'],row['policy']]=row
    matrix_gates=check_gates(matrix,sha(args.matrix_manifest),args.matrix_gates_dir,texts,reference)
    matrix_smoke=json.loads((args.matrix_gates_dir/'smoke.complete.json').read_text())
    assert matrix_smoke['base_gate_sha256']==base_gates
    selected={policy:variants[args.parent,policy] for policy in POLICIES}
    for row in selected.values():
        sass=subprocess.check_output([args.cuobjdump,'--dump-sass',row['executable']],text=True)
        assert 'GLOBALTIMER' not in sass.upper(), 'Performance binary must not contain a globaltimer probe'
        actual={n:function_summary(xs) for n,xs in sass_sections(sass).items()}
        for n,f in row['functions'].items():
            assert actual[n]['text_sha256']==f['text_sha256']
    export=None
    provenance=dict(parent_arm=args.parent,matrix_manifest_sha256=sha(args.matrix_manifest),
        base_manifest_sha256=sha(args.base_manifest),base_gate_sha256=base_gates,matrix_gate_sha256=matrix_gates,
        executable_sha256={p:r['sha256'] for p,r in selected.items()},
        loaded_identity_reference_function=reference,loaded_identity_scope='Previously verified exact module for the same residual kernel and executable; head count is a runtime launch parameter',
        globaltimer=False,NCU_in_this_runner=False)
    if args.parent=='softmax_oneadd':
        m=json.loads(args.oracle_manifest.read_text())
        assert m['status']=='HOST_EXPORT_COMPILED_ALL_DEVICE_WORDS_IDENTICAL_RUNTIME_PENDING'
        assert m['source_manifest_sha256']==sha(args.base_manifest)
        rows=[r for r in m['arms'] if r['arm']=='softmax_oneadd'];assert len(rows)==1;export=rows[0]
        assert export['every_device_function_machine_words_identical']
        assert export['original_executable_sha256']==base_hashes['softmax_oneadd']
        assert sha(export['executable'])==export['executable_sha256']
        sass=subprocess.check_output([args.cuobjdump,'--dump-sass',export['executable']],text=True)
        hashes={n:function_summary(xs)['text_sha256'] for n,xs in sass_sections(sass).items()}
        assert hashes==export['device_function_text_sha256']
        assert hashes=={n:f['text_sha256'] for n,f in base_arms['softmax_oneadd']['functions'].items()}
        provenance.update(oracle_manifest_sha256=sha(args.oracle_manifest),
            export_executable_sha256=export['executable_sha256'],uniform_oracle_source_sha256=sha(P/'run_softmax_bypass.py'))
    return selected,export,provenance


def check_pair(rows,parent,h):
    assert len(rows)==4
    assert {(r['policy'],r['q']) for r in rows}=={(p,q) for p in POLICIES for q in SMOKE_Q}
    for r in rows:
        assert r['h']==h and r['parent_arm']==parent and r['all_candidate_reference_finite']
        if parent==PARENTS[0] and r['policy']=='execute':
            assert r['application_exit']==0 and r['passed_O'] and r['passed_LSE']
    if parent=='softmax_oneadd':
        for q in SMOKE_Q:
            pair=[r for r in rows if r['q']==q];assert pair[0]['digests']==pair[1]['digests'], 'H40 oneadd skip/execute outputs differ'


def validate_accuracy(path,provenance,parent,h):
    gate=json.loads(path.read_text())
    assert gate['status']=='PASS_H40_COMBO_CORRECTNESS_ONLY' and gate['provenance']==provenance and gate['h']==h
    check_pair(gate['rows'],parent,h)
    for row in gate['rows']:
        log=Path(row['log']);assert sha(log)==row['log_sha256']
        checked=numeric(log.read_text(),parent,row['policy'],h,row['q'])
        # Regex diagnostics contain tuples in memory and JSON arrays on disk.
        # Compare their JSON representation; all values remain independently
        # reparsed from the immutable original log, including numeric errors.
        assert all(json.dumps(row[k],sort_keys=True)==json.dumps(v,sort_keys=True) for k,v in checked.items())
    if parent=='softmax_oneadd':
        assert len(gate['uniform_oracles'])==2
        assert {r['q'] for r in gate['uniform_oracles']}==set(SMOKE_Q)
        for record in gate['uniform_oracles']:
            q=record['q'];assert q in SMOKE_Q
            check_path=Path(record['oracle_json']);assert sha(check_path)==record['oracle_json_sha256']
            check=json.loads(check_path.read_text())
            assert check['status']=='PASS' and check['h']==h and check['q']==q and len(check['heads'])==h
            assert all(r['passed'] and r['failed_elements']==r['nonfinite']==0 for r in check['heads'])
            assert check['LSE']['passed']
            prefix=record['prefix']
            for name,value in check['input_sha256'].items():assert sha(prefix+'.'+name+'.bin')==value
            assert sha(prefix+'.meta.json')==record['metadata_sha256']
            assert sha(record['log'])==record['log_sha256']
            actual=digest(Path(record['log']).read_text(),h,q)
            assert actual==record['digests']==next(r['digests'] for r in gate['rows'] if r['q']==q)
    return dict(path=str(path.resolve()),sha256=sha(path),h=h,parent_arm=parent,
        native_execute_FA_golden=parent==PARENTS[0],real_quantized_V_uniform_oracle=parent=='softmax_oneadd')


def rebuild_accuracy_cpu(source,out,provenance,parent,h):
    """Reparse retained completed logs into new evidence; never edit old files."""
    assert not out.exists()
    gate_path=source/'accuracy.json';status_path=source/'status.json'
    original=json.loads(gate_path.read_text());failed=json.loads(status_path.read_text())
    assert failed['status']=='STOPPED' and original['provenance']==provenance and original['h']==h
    rows=[]
    for prior in original['rows']:
        log=Path(prior['log']);assert sha(log)==prior['log_sha256']
        parsed=numeric(log.read_text(),parent,prior['policy'],h,prior['q'])
        rows.append(dict(parsed,log=str(log),log_sha256=sha(log),assessment=prior['assessment']))
    check_pair(rows,parent,h)
    rebuilt=dict(original,rows=rows,status='PASS_H40_COMBO_CORRECTNESS_ONLY',
        CPU_revalidation=dict(GPU_launches=0,source_accuracy_sha256=sha(gate_path),
            source_failed_status_sha256=sha(status_path),source_directory=str(source.resolve()),
            reason='Normalize tuple/list JSON round-trip representation; independently reparse all original completed diagnostic logs',
            old_evidence_unchanged=True))
    out.mkdir(parents=True);candidate=out/'accuracy.rebuilt.json';save(candidate,rebuilt)
    validate_accuracy(candidate,provenance,parent,h)
    candidate.rename(out/'accuracy.json')
    gate=validate_accuracy(out/'accuracy.json',provenance,parent,h)
    save(out/'cpu_revalidation.json',dict(status='CPU_REVALIDATED_ORIGINAL_OUTPUTS',gate=gate,
        source_status=failed['status'],source_failure=failed.get('reason'),GPU_launches=0))
    return gate


def timing_qualification(assessment):
    labels=assessment.get('labels',[])
    reasons=[x for x in labels if 'FOREIGN_GPU_PROCESS_OBSERVED_DURING' in x
        or 'CONFIGURED_CLOCK_OR_POWER_LIMIT_CHANGED' in x or 'COVERAGE_INSUFFICIENT' in x
        or x in ('NO_COMPLETE_CAPTURE_BOUNDARIES','INVALID_CAPTURE_BOUNDARY_ORDER')]
    if not assessment.get('configured_clock_power_stable_observed'):reasons.append('CONFIGURATION_STABILITY_NOT_OBSERVED')
    if assessment.get('foreign'):reasons.append('FOREIGN_GPU_PROCESS_OBSERVED')
    if assessment.get('boundary_query_foreign'):reasons.append('FOREIGN_GPU_PROCESS_IN_BOUNDARY_QUERY')
    return dict(observed_gap_timing_eligible=not reasons,exclusion_reasons=reasons,
        eligible_for_clean_best=False,scope='Whole-process sampled telemetry, not proof of exclusive GPU kernels; no clean best-performance claim')


def summarize(paths,out):
    assert not out.exists();rows=[];seen=set()
    sys.path.insert(0,str(P.parent/'ldred_model_20261127'))
    from run_ablation import kernel_times
    for path in paths:
        if path.is_dir():path=path/'result.json'
        r=json.loads(path.read_text());assert r['status']=='SHORT_BATCH_RECORDED' and r['h']==40
        assert r['sequence'] in SHAPES and r['parent_arm'] in PARENTS and r['policy'] in POLICIES
        assert r['warmup']==10 and len(r['samples_ms'])==2 and not r['globaltimer']
        key=(r['sequence'],r['parent_arm'],r['policy']);assert key not in seen;seen.add(key)
        assert sha(r['log'])==r['log_sha256']
        assert digest(Path(r['log']).read_text(),40,r['sequence'])==r['digests']
        assert sha(r['accuracy_gate']['path'])==r['accuracy_gate']['sha256']
        assert sha(r['sqlite'])==r['sqlite_sha256']
        measured,_,kernel=kernel_times(Path(r['sqlite']),2)
        assert measured==r['samples_ms'] and kernel==r['kernel'], 'Saved duration differs from actual NSYS main-kernel records'
        assert r['qualification']==timing_qualification(r['assessment'])
        r['input_file']=str(path.resolve());r['input_sha256']=sha(path);rows.append(r)
    for field in ('matrix_manifest_sha256','base_manifest_sha256','base_gate_sha256','matrix_gate_sha256'):
        assert len({json.dumps(r['provenance'][field],sort_keys=True) for r in rows})==1, 'Do not mix different artifact/gate versions'
    equality=[]
    for q in SHAPES:
        pair=[r for r in rows if r['sequence']==q and r['parent_arm']=='softmax_oneadd']
        if len(pair)==2:
            assert pair[0]['digests']==pair[1]['digests'], 'Large H40 oneadd skip/execute output mismatch'
            equality.append(dict(sequence=q,h=40,oneadd_skip_execute_digest_equal=True))
    expected={(q,p,s) for q in SHAPES for p in PARENTS for s in POLICIES}
    out.mkdir(parents=True)
    save(out/'summary.json',dict(status='H40_INDEPENDENT_GAP_OBSERVATIONS',rows=rows,
        missing=[list(x) for x in sorted(expected-seen)],oneadd_large_shape_digest_checks=equality,
        eligible_for_clean_best=False,whole_exclusive_window=False,
        interpretation='Different softmax/O policies change math. All policies use H40 and exact same main-kernel duration definition. Nominal dense FA FLOPs for oneadd/forced skip are a workload convention, not executed FLOPs.'))
    print(json.dumps(dict(status='H40_SUMMARY_WRITTEN',rows=len(rows),oneadd_equality=equality),indent=2))


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--phase',choices=('accuracy','perf','summary'),required=True)
    ap.add_argument('--parent',choices=PARENTS,default=PARENTS[0]);ap.add_argument('--policy',choices=POLICIES,default='skip')
    ap.add_argument('--heads',type=int,choices=(40,),default=40)
    ap.add_argument('--sequence',type=int,choices=SHAPES,default=170100)
    ap.add_argument('--out-dir',type=Path,required=True);ap.add_argument('--accuracy-gate',type=Path)
    ap.add_argument('--revalidate-from',type=Path,help='CPU-only rebuild of a completed accuracy attempt that failed representation validation; preserves original files')
    ap.add_argument('--inputs',type=Path,nargs='+')
    ap.add_argument('--gap-timeout',type=float,default=60);ap.add_argument('--timeout',type=float,default=1800)
    ap.add_argument('--matrix-manifest',type=Path,default=P/'recompiled_corr_policy_v1/recompiled_corr_policy_static_audit.json')
    ap.add_argument('--matrix-gates-dir',type=Path,default=P/'recompiled_corr_policy_runs')
    ap.add_argument('--base-manifest',type=Path,default=P/'softmax_bypass_build/build_manifest.json')
    ap.add_argument('--base-runs-dir',type=Path,default=P/'softmax_bypass_runs')
    ap.add_argument('--oracle-manifest',type=Path,default=P/'uniform_oracle_build/oracle_build_manifest.json')
    ap.add_argument('--old-dir',type=Path,default=P.parent/'ldred_model_20261127')
    ap.add_argument('--cuobjdump',default='/usr/local/cuda/bin/cuobjdump');ap.add_argument('--nsys',default='/usr/local/bin/nsys')
    mode=ap.add_mutually_exclusive_group();mode.add_argument('--run',action='store_true');mode.add_argument('--cpu-audit',action='store_true')
    args=ap.parse_args();assert 0<args.gap_timeout<=120 and 0<args.timeout<=1800
    plan=dict(phase=args.phase,parent_arm=args.parent,policies=list(POLICIES) if args.phase=='accuracy' else [args.policy],
        h=args.heads,b=1,d=128,accuracy_q=list(SMOKE_Q),performance_sequence=args.sequence,warmup=10,samples=2,
        accuracy_processes=6 if args.parent=='softmax_oneadd' else 4,perf_processes=1,
        real_V_uniform_oracle='Reuse exact host-export binary and FP64 actual quantized V/SFV reference at H40, q129/8193 only',
        clocks_changed=False,H16_evidence_changed=False,globaltimer=False,NCU=False,eligible_for_clean_best=False)
    if not args.run and not args.cpu_audit:print(json.dumps(dict(status='PLAN_ONLY_NO_GPU',**plan),indent=2));return
    if args.phase=='summary':
        assert args.inputs and not args.run,'Summary is CPU only: use --cpu-audit with --inputs'
        summarize(args.inputs,args.out_dir.resolve());return
    assert sys.platform.startswith('linux')
    selected,export,provenance=artifacts(args)
    if args.revalidate_from:
        assert args.cpu_audit and not args.run and args.phase=='accuracy'
        gate=rebuild_accuracy_cpu(args.revalidate_from,args.out_dir.resolve(),provenance,args.parent,args.heads)
        print(json.dumps(dict(status='CPU_REVALIDATED_ORIGINAL_OUTPUTS',gate=gate,GPU_launches=0),indent=2));return
    gate_path=(args.accuracy_gate or P/('combo_h40_accuracy_'+args.parent+'_v1/accuracy.json')).resolve()
    if args.cpu_audit:
        gate=validate_accuracy(gate_path,provenance,args.parent,args.heads) if gate_path.exists() else None
        print(json.dumps(dict(status='CPU_ARTIFACT_GATES_PASS_NO_GPU',provenance=provenance,H40_accuracy_gate=gate,plan=plan),indent=2));return
    gate=validate_accuracy(gate_path,provenance,args.parent,args.heads) if args.phase=='perf' else None
    if args.phase=='accuracy' and args.parent=='softmax_oneadd':import numpy  # Dependency before any GPU launch.
    out=args.out_dir.resolve();assert not out.exists();out.mkdir(parents=True)
    sys.path.insert(0,str(args.old_dir))
    env=dict(os.environ,FA_OUTPUT_DIGEST='1',FA_VERIFY_DIAG='1')
    for field in ('PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT','FA_UNIFORM_DUMP_PREFIX'):env.pop(field,None)
    record=dict(status='STARTING',plan=plan,provenance=provenance,h=args.heads,rows=[],uniform_oracles=[])
    save(out/'status.json',record)
    try:
        if args.phase=='accuracy':
            for q in SMOKE_Q:
                for policy,row in selected.items():
                    cmd=[sys.executable,str(Path(__file__).resolve()),'--child']+command(row['executable'],args.heads,q,verify=True)
                    log,assessment=monitored(cmd,out/f'q{q}_{policy}',env,args.gap_timeout,args.timeout)
                    result=numeric(log.read_text(),args.parent,policy,args.heads,q)
                    result.update(log=str(log),log_sha256=sha(log),assessment=assessment)
                    record['rows'].append(result);save(out/'status.json',record)
                if args.parent=='softmax_oneadd':
                    pair=[r for r in record['rows'] if r['q']==q]
                    assert pair[0]['digests']==pair[1]['digests']
                    runout=out/f'q{q}_uniform_export';prefix=runout/'dump'
                    cmd=command(export['executable'],args.heads,q,export=True)
                    log,assessment=monitored(cmd,runout,dict(env,FA_UNIFORM_DUMP_PREFIX=str(prefix)),args.gap_timeout,args.timeout)
                    exported=digest(log.read_text(),args.heads,q);assert exported==pair[0]['digests']
                    meta=json.loads(Path(str(prefix)+'.meta.json').read_text())
                    assert {k:meta[k] for k in ('b','h','q','k','d')}==dict(b=1,h=args.heads,q=q,k=q,d=128)
                    # Bind mathematical oracle data to this exact measured
                    # output, not just an independently passing output file.
                    for name in ('O','LSE'):
                        raw=Path(str(prefix)+'.'+name+'.bin').read_bytes()
                        assert exported[name]==dict(bytes=len(raw),fnv1a=fnv1a(raw))
                    check=uniform_oracle(prefix);assert check['status']=='PASS' and check['h']==args.heads
                    oracle_json=runout/'oracle.json';save(oracle_json,check)
                    record['uniform_oracles'].append(dict(q=q,h=args.heads,prefix=str(prefix),
                        digests=exported,log=str(log),log_sha256=sha(log),assessment=assessment,
                        metadata_sha256=sha(str(prefix)+'.meta.json'),oracle_json=str(oracle_json),oracle_json_sha256=sha(oracle_json)))
                    save(out/'status.json',record)
            check_pair(record['rows'],args.parent,args.heads)
            record['status']='PASS_H40_COMBO_CORRECTNESS_ONLY';save(out/'accuracy.json',record)
            validate_accuracy(out/'accuracy.json',provenance,args.parent,args.heads)
        else:
            runout=out/'profile';prefix=runout/'capture'
            cmd=[args.nsys,'profile','--trace=cuda,nvtx','--sample=none','--cpuctxsw=none',
                '--force-overwrite=false','-o',str(prefix)]+command(selected[args.policy]['executable'],args.heads,args.sequence)
            log,assessment=monitored(cmd,runout,env,args.gap_timeout,args.timeout)
            db=runout/'capture.sqlite'
            with (out/'nsys_export.log').open('w') as stream:
                subprocess.run([args.nsys,'export','--type=sqlite','--output',str(db),str(prefix)+'.nsys-rep'],
                    check=True,stdout=stream,stderr=subprocess.STDOUT)
            from run_ablation import kernel_times
            times,attrs,kernel=kernel_times(db,2)
            assert len(times)==2 and all(math.isfinite(t) and t>0 for t in times)
            assert 'ResidualMask' in kernel and 'VariableLength' not in kernel
            qualification=timing_qualification(assessment)
            result=dict(status='SHORT_BATCH_RECORDED',parent_arm=args.parent,policy=args.policy,h=args.heads,b=1,d=128,
                sequence=args.sequence,warmup=10,samples_ms=times,observed_best_ms=min(times),median_ms=statistics.median(times),
                best_ms=min(times) if qualification['observed_gap_timing_eligible'] else None,
                nominal_dense_FA_tflops_at_observed_best=4*args.heads*args.sequence**2*128/(min(times)*1e9),
                digests=digest(log.read_text(),args.heads,args.sequence),kernel=kernel,attributes=attrs,
                assessment=assessment,qualification=qualification,globaltimer=False,provenance=provenance,
                accuracy_gate=gate,log=str(log),log_sha256=sha(log),sqlite=str(db),sqlite_sha256=sha(db),
                metric='Only two NSYS main-kernel GPU durations after exactly ten warmups; initialization, host loops, launch overhead and waits excluded',
                semantics='Native execute is FA; native skip and oneadd controls alter math. Nominal dense FA throughput is a workload convention, not actual executed FLOPs.')
            save(out/'result.json',result);record.update(status='SHORT_BATCH_RECORDED',result=result)
        print(json.dumps(dict(status=record['status'],out=str(out),h=args.heads,parent_arm=args.parent,
            policy=args.policy if args.phase=='perf' else list(POLICIES)),indent=2),flush=True)
    except BaseException as error:
        record.update(status='STOPPED',reason=repr(error));raise
    finally:save(out/'status.json',record)


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--child':
        result=subprocess.run(sys.argv[2:]);print('RECOMPILED_APPLICATION_EXIT',result.returncode,flush=True);sys.exit(0)
    main()
