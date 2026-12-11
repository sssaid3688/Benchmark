"""One bounded combo/window in an observed GPU gap; default CPU plan only.

Independent small-shape validation and optional off/probe capture. This does
not replace the strict matrix/identity/ABBA gates or establish clean timing.
No kernel modification, NCU, clock change, automatic queue, or retry.
"""
import argparse
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time
import traceback

from run_combo_timeline import (P, PARENTS, POLICIES, Q, check_matrix_gates, diagnostics, name_of,
                                parse_output, sha, validate_manifest, write_json)


def assess(samples, preflight):
    """Conservative whole-process envelope, not exact kernel-time telemetry."""
    all_samples = preflight + samples
    foreign = sorted({str(x) for s in samples for x in s.get('foreign', [])})
    configs = sorted({s['clock_power_config']['value'] for s in all_samples
                      if 'clock_power_config' in s})
    values = []
    for s in samples:
        try:
            fields = [float(x.strip()) for x in s['gpu'].split(',')[:3]]
            if len(fields) == 3 and all(math.isfinite(x) for x in fields): values.append(fields)
        except (ValueError, KeyError): pass
    centers = sorted((s['query_start_ns'] + s['query_end_ns']) / 2 for s in samples)
    gaps = [(b-a)/1e9 for a,b in zip(centers,centers[1:])]
    coverage = (len(samples) >= 2 and len(values) == len(samples)
                and all('clock_power_config' in s and 'error' not in s for s in all_samples)
                and max(gaps, default=float('inf')) <= 1.0)
    reasons = []
    if foreign: reasons.append('FOREIGN_GPU_PROCESS_OBSERVED')
    if len(configs) > 1: reasons.append('CONFIGURED_CLOCK_OR_POWER_CHANGED')
    if not coverage: reasons.append('INSUFFICIENT_MONITOR_COVERAGE')
    return dict(scope='Whole owned application/profiler process envelope including setup, warmup and export; not exact kernel intervals',
        foreign=foreign, configured_clock_power=configs,
        configured_clock_power_stable_observed=len(configs)==1,
        sampled_actual_SM_MHz_range=[min(v[1] for v in values), max(v[1] for v in values)] if values else None,
        sampled_actual_MEM_MHz_range=[min(v[2] for v in values), max(v[2] for v in values)] if values else None,
        observed_SM_MEM_MHz=sorted({(v[1],v[2]) for v in values}),
        telemetry_samples=len(samples), maximum_sample_gap_seconds=max(gaps, default=None),
        monitor_coverage_sufficient=coverage, contamination_or_coverage_reasons=reasons,
        observed_gap_timing_eligible=not reasons,
        eligible_for_clean_best=False, whole_exclusive_window_confirmed=False,
        interpretation='Uninterfered samples can support a labelled gap observation only. No clean best-performance claim; sampled clocks/processes can miss brief changes. Actual SM frequency variation can be normal boost, power or thermal behaviour. Application clocks/power are recorded; locked-clock ranges are not fully exposed by these read-only query fields.')


def static_gates(args, manifest, selected):
    """Read existing matrix gates; never re-run their GPU validation here."""
    from prepare_allhw_exp import sass_sections, function_summary
    matrix_smoke,matrix_arms,matrix_gate_hashes=check_matrix_gates(manifest,args.matrix_manifest,
        args.matrix_gates_dir,args.base_runs_dir,args.old_dir)
    matrix = json.loads(args.matrix_manifest.read_text())
    assert matrix['status'] == 'STATIC_PREDICATE_PATCH_PASS_RUNTIME_PENDING'
    old = [x for x in matrix['variants'] if x['parent_arm']==args.parent and x['policy']==args.policy]
    assert len(old)==1
    off = selected['off']
    for symbol, entry in old[0]['functions'].items():
        assert off['functions'][symbol]['text_sha256']==entry['text_sha256']
    for row in selected.values():
        text = subprocess.check_output([args.cuobjdump, '--dump-sass', row['executable']], text=True)
        actual = {name:function_summary(xs) for name,xs in sass_sections(text).items()}
        assert actual==row['functions'], 'Full device code differs from audited policy manifest'
    result = dict(policy_manifest_sha256=sha(args.manifest.read_bytes()),
        matrix_manifest_sha256=sha(args.matrix_manifest.read_bytes()),
        binary_sha256={v:r['sha256'] for v,r in selected.items()},
        full_selected_device_words_verified=True, off_matches_static_matrix=True,
        prior_complete_matrix_runtime_required=True,matrix_gate_sha256=matrix_gate_hashes,
        scope='Reads completed matrix smoke/identity gates; independent timer smoke below does not replace strict full timeline/ABBA series')
    oracle = None
    if args.parent=='softmax_oneadd':
        path=args.base_runs_dir/'oracle.complete.json'; oracle=json.loads(path.read_text())
        assert oracle['status']=='PASS'
        for q in (129,257,8193):
            matches=[r for r in oracle['results'] if r.get('arm')=='softmax_oneadd' and r.get('q')==q]
            assert len(matches)==1 and matches[0]['oracle_status']=='PASS'
        result['base_uniform_oracle_sha256']=sha(path.read_bytes())
        result['oracle_link']='Require newly measured q129 (and q8193 when sampled) O/LSE digests to match passed independent uniform-P oracle'
    return result, oracle, matrix_smoke, matrix_arms[args.parent,args.policy]['arm']


def check_smoke(rows, parent, policy, window):
    qs=(129,8193 if window=='early' else 18433)
    assert len(rows)==4
    for q in qs:
        pair=[r for r in rows if r['q']==q]
        assert len(pair)==2 and [r['view'] for r in pair]==['off',window]
        assert all(r['parent_arm']==parent and r['policy']==policy and r['finite'] for r in pair)
        assert pair[0]['digests']==pair[1]['digests']
        assert pair[1]['complete_window']==(q!=129)
        if parent=='native_publication_control' and policy=='execute':
            assert all(r['passed_O'] and r['passed_LSE'] and r['application_exit']==0 for r in pair)
        if q!=129:
            assert len(pair[1]['correction_flags'])==32
            assert all(r[3]==int(policy=='execute') for r in pair[1]['correction_flags'])


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--run',action='store_true')
    ap.add_argument('--check-static',action='store_true',help='CPU code/hash/existing-gate checks only; no GPU or process/clock queries')
    ap.add_argument('--phase',choices=('smoke','perf','smoke-perf'),default='smoke')
    ap.add_argument('--parent',choices=PARENTS,default=PARENTS[0])
    ap.add_argument('--policy',choices=POLICIES,default='skip')
    ap.add_argument('--window',choices=('early','late'),default='early')
    ap.add_argument('--out-dir',type=Path,required=True)
    ap.add_argument('--smoke-gate',type=Path)
    ap.add_argument('--manifest',type=Path,default=P/'combo_timeline_policy_build/policy_manifest.json')
    ap.add_argument('--matrix-manifest',type=Path,default=P/'recompiled_corr_policy_v1/recompiled_corr_policy_static_audit.json')
    ap.add_argument('--matrix-gates-dir',type=Path,default=P/'recompiled_corr_policy_runs')
    ap.add_argument('--base-runs-dir',type=Path,default=P/'softmax_bypass_runs')
    ap.add_argument('--old-dir',type=Path,default=P.parent/'ldred_model_20261127')
    ap.add_argument('--cuobjdump',default='/usr/local/cuda/bin/cuobjdump')
    ap.add_argument('--nsys',default='nsys')
    ap.add_argument('--timeout',type=float,default=900)
    args=ap.parse_args()
    plan=dict(status='RUN_REQUESTED' if args.run else 'PLAN_ONLY_NO_GPU',mode='opportunistic',phase=args.phase,
        parent_arm=args.parent,policy=args.policy,window=args.window,
        smoke_q=[129,8193 if args.window=='early' else 18433],smoke_processes=4,
        perf_q=Q,perf_order=['off',args.window],perf_processes=2,warmup=10,iterations=10,
        NCU=False,SourceCounters=False,clock_changes=False,automatic_retry=False,
        exclusive_window=False,scope='One combo/window only; process-free preflight before every executable; no whole-series claim; no clean best',
        correctness='Native execute requires FA golden. Other controls require finite diagnostics and own off/probe O/LSE digest equality. Oneadd additionally matches existing independent uniform-P oracle where q overlaps.')
    assert not(args.run and args.check_static)
    if not args.run and not args.check_static: print(json.dumps(plan,indent=2));return
    assert sys.platform.startswith('linux') and not args.out_dir.exists()
    assert 0<args.timeout<=1200
    if args.phase=='perf': assert args.smoke_gate is not None, 'Independent matching smoke gate required'
    manifest=json.loads(args.manifest.read_text());variants=validate_manifest(manifest)
    selected={v:variants[args.parent,args.policy,v] for v in ('off',args.window)}
    gates,oracle,matrix_smoke,matrix_arm=static_gates(args,manifest,selected)
    if args.check_static:
        print(json.dumps(dict(status='STATIC_AND_EXISTING_GATES_PASS_NO_GPU',gates=gates),indent=2));return
    smoke_rows=[]
    if args.phase=='perf':
        prior=json.loads(args.smoke_gate.read_text())
        assert prior['status']=='SHORT_BATCH_RECORDED' and prior['gates']==gates
        assert prior['plan']['mode']=='opportunistic' and prior['plan']['window']==args.window
        smoke_rows=[r for r in prior['results'] if r['kind']=='smoke']
        check_smoke(smoke_rows,args.parent,args.policy,args.window)
    sys.path.insert(0,str(args.old_dir))
    from run_ablation import gpu_state,process_identity,kernel_times
    from run_keep_score_load_nop import clock_state
    from run_p32_full import monitored_run_now
    out=args.out_dir.resolve();out.mkdir(parents=True)
    record=dict(status='STARTED',plan=plan,gates=gates,time=time.time(),results=[],
        strict_complete=False,eligible_for_clean_best=False,no_NCU=True,no_SourceCounters=True)
    if args.smoke_gate:
        record['smoke_gate']=dict(path=str(args.smoke_gate),sha256=sha(args.smoke_gate.read_bytes()),results=smoke_rows)
    write_json(out/'batch.started.json',record)
    env=dict(os.environ,FA_OUTPUT_DIGEST='1',FA_VERIFY_DIAG='1')
    for field in ('CUDA_DISABLE_PTX_JIT','CUDA_FORCE_PTX_JIT','FA_UNIFORM_DUMP_PREFIX'): env.pop(field,None)

    def monitor(*argv):
        start=time.monotonic_ns()
        state=gpu_state(*argv)
        # Read-only monitoring: a clock change contaminates timing but does
        # not invalidate completed mathematical output or kill a foreign PID.
        state['clock_power_config']=clock_state()
        state.update(query_start_ns=start,query_end_ns=time.monotonic_ns())
        return state

    def command(row,q,verify=False,warm=0,iterations=1):
        return [row['executable'],'--b=1','--h=16',f'--q={q}',f'--k={q}','--d=128','--mask=no',
            '--tensor_ring_buffers=1',f'--warmup_iterations={warm}',f'--iterations={iterations}']+(['--verify'] if verify else [])

    def run(cmd,key):
        prefix=out/key
        # Existing watchdog checks every launch, terminates only its own new
        # process group if foreign work appears, and preserves failed evidence.
        monitored_run_now(cmd,prefix,env,args.timeout,gpu_state=monitor,process_identity=process_identity)
        samples=[json.loads(x) for x in prefix.with_suffix('.telemetry.jsonl').read_text().splitlines()]
        preflight=json.loads(prefix.with_suffix('.settling.json').read_text())['samples']
        return prefix,prefix.with_suffix('.log').read_text(),assess(samples,preflight)

    def save(row):
        record['results'].append(row);write_json(out/'batch.partial.json',record)
        print('RECORDED',row['key'],flush=True)

    try:
        if args.phase in ('smoke','smoke-perf'):
            for q in plan['smoke_q']:
                reference=None
                for view,row in selected.items():
                    key=f'smoke_q{q}_{name_of(row)}'
                    cmd=[sys.executable,str(P/'run_combo_timeline.py'),'--child']+command(row,q,verify=True)
                    _,text,assessment=run(cmd,key)
                    info=diagnostics(text,args.parent==PARENTS[0] and args.policy=='execute')
                    parsed=parse_output(text,row,q)
                    if view=='off':reference=parsed['digests']
                    assert parsed['digests']==reference, 'Probe output differs from own policy off output'
                    if q in (129,8193):
                        prior=[r for r in matrix_smoke['results'] if r['arm']==matrix_arm and r['q']==q]
                        assert len(prior)==1 and parsed['digests']==prior[0]['digests'], 'Timeline output differs from validated same-policy matrix output'
                    if oracle is not None and q in (129,8193):
                        matched=[r for r in oracle['results'] if r['arm']=='softmax_oneadd' and r['q']==q]
                        assert parsed['digests']==matched[0]['digests'], 'Oneadd output differs from independently checked uniform-P output'
                    item=dict(key=key,kind='smoke',q=q,parent_arm=args.parent,policy=args.policy,view=view,
                        window=args.window,arm=name_of(row),assessment=assessment,**info,**parsed)
                    save(item);smoke_rows.append(item)
            check_smoke(smoke_rows,args.parent,args.policy,args.window)
            # A completed independent correctness gate survives a later busy
            # GPU or failed performance case in this same short batch.
            smoke_record=dict(record,status='SHORT_BATCH_RECORDED',results=smoke_rows)
            write_json(out/'smoke.complete.json',smoke_record)
        if args.phase in ('perf','smoke-perf'):
            reference=None
            for position,(view,row) in enumerate(selected.items()):
                comparison=args.parent+'_'+args.policy+'_'+args.window
                key=f'perf_q{Q}_{comparison}_ab{position}'
                cmd=[args.nsys,'profile','--trace=cuda','--sample=none','--cpuctxsw=none','--export=sqlite',
                    '--force-overwrite=false','--output='+str(out/key)]+command(row,Q,warm=10,iterations=10)
                prefix,text,assessment=run(cmd,key)
                times,attributes,kernel=kernel_times(prefix.with_suffix('.sqlite'),10)
                assert len(times)==10 and all(math.isfinite(t) and t>0 for t in times)
                assert 'ResidualMask' in kernel and 'VariableLength' not in kernel
                parsed=parse_output(text,row,Q)
                if view=='off':reference=parsed['digests']
                assert parsed['digests']==reference, 'Large-shape probe/off output differs'
                save(dict(key=key,kind='performance',q=Q,parent_arm=args.parent,policy=args.policy,
                    view=view,window=args.window,arm=name_of(row),comparison=comparison,position=position,
                    assessment=assessment,ms=times,observed_best_ms=min(times),median_ms=statistics.median(times),
                    best_ms=min(times) if assessment['observed_gap_timing_eligible'] else None,
                    eligible_for_clean_best=False,attributes=attributes,kernel=kernel,warmup=10,iterations=10,
                    full_golden=False,**parsed))
        record.update(status='SHORT_BATCH_RECORDED',time=time.time(),correctness_gate='OWN_POLICY_OFF_PROBE_SMOKE_PASS')
        write_json(out/'batch.complete.json',record)
        print('COMBO_TIMELINE_SHORT_BATCH_RECORDED',str(out),flush=True)
    except BaseException as error:
        record.update(status='ISOLATED_INCOMPLETE',error=repr(error),traceback=traceback.format_exc(),time=time.time())
        write_json(out/'batch.stopped.json',record)
        raise


if __name__=='__main__':main()
