"""Five-arm ordinary compute counters. Default plan only; no timer probes.

Reads the corresponding nine-arm smoke/identity gates. Profiles one launch per
arm after ten warmups; NCU duration is diagnostic, never clean performance.
"""
import argparse
from decimal import Decimal
from fractions import Fraction
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback

P = Path(__file__).resolve().parent
COMBOS = [('native_publication_control', x) for x in ('native', 'skip', 'execute')] + [('softmax_oneadd', x) for x in ('skip', 'execute')]
ARM_NAMES = [parent+'_corr_'+policy for parent,policy in COMBOS]
OPS = 'sm__ops_path_tensor_op_utcqmma_src_fp8_dst_fp32_sparsity_off.sum'
INST = 'sm__inst_executed_pipe_tensor.sum'
READ = 'sm__mem_tensor_reads_op_ldt.sum'
WRITE = 'sm__mem_tensor_writes_op_stt.sum'
METRICS = ['gpu__time_duration.sum', 'sm__cycles_elapsed.avg', OPS, INST,
           'sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed',
           'sm__mem_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed', READ, WRITE,
           'smsp__issue_active.avg.per_cycle_active', 'smsp__warps_eligible.avg.per_cycle_active']
C, N = 21280, 1329
EXPECTED_OPS, EXPECTED_INST = 4*C*N*128**3, 4*C*N
EVIDENCE_SHA = 'b572a7d445a1c6bd8b447318c43e19671b5cd073ac439748a1a7c09ccd97a060'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def integer(value):
    number = Decimal(value.replace(',', ''))
    assert number.is_finite() and number == number.to_integral_value()
    return int(number)


def fraction_json(numerator, denominator):
    if not denominator: return None
    value = Fraction(numerator, denominator)
    return dict(numerator=value.numerator, denominator=value.denominator, decimal=float(value))


def logical_tmem(parent, policy):
    score = C*N*65536 if parent == 'native_publication_control' else 0
    packed_p, stats_read, stats_write, final_o = C*N*16384, C*N*1024, C*(N+1)*1024, C*65536
    max_u = C*(N-1)*65536
    u = 0 if policy == 'skip' else max_u if policy == 'execute' else None
    read_base, write_base = score+stats_read+final_o, packed_p+stats_write
    return dict(CTA_count=C, KV_steps=N, score_logical_B=score, packed_P_logical_B=packed_p,
                stats_read_logical_B=stats_read, stats_write_logical_B=stats_write, final_O_read_logical_B=final_o,
                correction_read_write_U_logical_B=u, max_U_logical_B=max_u,
                read_without_correction_logical_B=read_base, write_without_correction_logical_B=write_base,
                total_read_logical_B=read_base+u if u is not None else None,
                total_write_logical_B=write_base+u if u is not None else None,
                limitation='Logical LDT/STT payload model only; excludes MMA/UTCCP TMEM traffic. Hardware raw units are not assumed to equal these bytes.')


def model_comparison(model, raw_read, raw_write):
    result = dict(raw_read=raw_read, raw_write=raw_write,
        difference_scale_hypothesis=fraction_json(model['read_without_correction_logical_B']-model['write_without_correction_logical_B'], raw_read-raw_write),
        interpretation='These ratios test a model-to-counter relationship; no fixed 256 factor or physical transaction unit is assumed.')
    if model['correction_read_write_U_logical_B'] is not None:
        a = fraction_json(model['total_read_logical_B'], raw_read)
        b = fraction_json(model['total_write_logical_B'], raw_write)
        result.update(forced_read_model_to_raw_ratio=a, forced_write_model_to_raw_ratio=b,
                      forced_read_write_ratio_equal=a is not None and a == b)
    return result


def check_gates(manifest, manifest_hash, directory, texts, reference):
    all_hashes = {row['arm']: row['sha256'] for row in manifest['variants']}
    assert len(all_hashes) == 9
    gates, file_hashes = {}, {}
    for phase in ('smoke', 'identity'):
        assert not (directory / (phase+'.stopped.json')).exists()
        path = directory / (phase+'.complete.json'); gate = json.loads(path.read_text())
        assert gate['status'] == 'PASS' and gate['patch_manifest_sha256'] == manifest_hash
        assert gate['binary_sha256'] == all_hashes, 'Gate must cover this exact nine-arm matrix'
        gates[phase] = gate; file_hashes[phase] = sha(path.read_bytes())
    assert gates['smoke']['base_gate_sha256'] == gates['identity']['base_gate_sha256']
    for variant in manifest['variants']:
        name = variant['arm']
        for q in (129, 8193):
            rows = [row for row in gates['smoke']['results'] if row['arm'] == name and row['q'] == q]
            assert len(rows) == 1
            assert rows[0].get('all_candidate_reference_finite') or rows[0].get('finite_inherited_from_oracle'), 'Finite smoke proof missing'
        rows = [row for row in gates['identity']['results'] if row['arm'] == name and row['q'] == 8193]
        assert len(rows) == 1 and rows[0]['exact_module']
        assert rows[0]['exact_function'] == reference and rows[0]['function_sha256'] == sha(texts[name])
    return file_hashes


def ncu_command(args, row, prefix, help_text):
    command=[args.ncu,'--config-file','off','--clock-control',args.clock_control]
    if args.pipeline_boost_state!='omit':command+=['--pipeline-boost-state',args.pipeline_boost_state]
    command += ['--cache-control','none','--kernel-name-base','demangled','--kernel-name','regex:Sm100FmhaFwdKernelTmaWarpspecialized',
        '--launch-skip','10','--launch-count','1','--metrics',','.join(METRICS),'--export',str(prefix)]
    if '--disable-extra-suffixes' in help_text:command+=['--disable-extra-suffixes']
    return command+[row['executable'],'--b=1','--h=16','--q=170100','--k=170100','--d=128','--mask=no',
                    '--tensor_ring_buffers=1','--warmup_iterations=10','--iterations=1']


def forced_deltas(rows):
    deltas=[]
    for parent in ('native_publication_control','softmax_oneadd'):
        pair={x['policy']:x for x in rows if x['parent_arm']==parent}
        if not {'skip','execute'} <= pair.keys():continue
        a,b=pair['skip'],pair['execute']
        dr=integer(b['metrics'][READ])-integer(a['metrics'][READ]);dw=integer(b['metrics'][WRITE])-integer(a['metrics'][WRITE])
        deltas.append(dict(parent_arm=parent,comparison='force_execute minus force_skip',raw_read_delta=dr,raw_write_delta=dw,
            expected_logical_read_and_write_delta=C*(N-1)*65536,raw_read_write_deltas_equal=dr==dw,
            logical_to_raw_read_scale=fraction_json(C*(N-1)*65536,dr),logical_to_raw_write_scale=fraction_json(C*(N-1)*65536,dw)))
    return deltas


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--run', action='store_true')
    ap.add_argument('--exclusive-clock-window-confirmed', action='store_true')
    ap.add_argument('--clock-window-note', default='')
    ap.add_argument('--single-arm',choices=ARM_NAMES,help='Exactly one of the existing five uninstrumented arms')
    ap.add_argument('--opportunistic',action='store_true',help='Single-arm observed gap; no entire-window exclusivity claim')
    ap.add_argument('--clock-control',choices=['base','none'],default='base')
    ap.add_argument('--pipeline-boost-state',choices=['stable','omit'],default='stable')
    ap.add_argument('--check-only',action='store_true',help='Verify nine-arm gates and timer-free SASS using CPU only')
    ap.add_argument('--manifest', type=Path, default=P/'recompiled_corr_policy_v1/recompiled_corr_policy_static_audit.json')
    ap.add_argument('--gates-dir', type=Path, default=P/'recompiled_corr_policy_runs')
    ap.add_argument('--out-dir', type=Path, default=P/'combo_counter_runs')
    ap.add_argument('--old-dir', type=Path, default=P.parent/'ldred_model_20261127')
    ap.add_argument('--ncu', default='/opt/nvidia/nsight-compute/2025.3.1/ncu')
    args = ap.parse_args()
    if args.run and args.check_only:ap.error('--check-only does not allow --run')
    if args.opportunistic:
        if not args.single_arm or args.clock_control!='none' or args.pipeline_boost_state!='omit':
            ap.error('--opportunistic requires --single-arm, --clock-control none and --pipeline-boost-state omit')
        if args.exclusive_clock_window_confirmed:ap.error('Do not assert an exclusive window for opportunistic mode')
    elif args.clock_control!='base' or args.pipeline_boost_state!='stable':
        ap.error('Strict mode retains base clocks and stable boost; use explicit single-arm opportunistic mode for none/omit')
    selected=[pair for pair in COMBOS if not args.single_arm or pair[0]+'_corr_'+pair[1]==args.single_arm]
    plan = dict(GPU_execution_requested=args.run, combos=selected, b=1, h=16, q=170100, k=170100, d=128,
                metrics=METRICS, processes=len(selected), warmup=10, profiled_launches_per_process=1, max_passes=5,
                mode='opportunistic_single_arm' if args.opportunistic else 'strict',
                clock_control=args.clock_control,pipeline_boost_state=args.pipeline_boost_state,
                SourceCounters=False, globaltimer=False, software_SASS_metrics=False,
                expected_fp8_ops=EXPECTED_OPS, expected_tensor_instructions=EXPECTED_INST,
                metric_evidence=dict(file='ordinary_compute_h16_q170100_native.csv', sha256=EVIDENCE_SHA,
                                     observed_passes_for_larger_15_metric_pack=5),
                timing='NCU timing is diagnostic; do not replace clean NSYS results',
                clock_gate=('One observed process-free start gap; whole-process telemetry; stop only own group on foreign work/config changes. No exclusivity claim, queue or retry.' if args.opportunistic else
                            'Entire exclusive window must be confirmed; no queue or retry'))
    if not args.run and not args.check_only:
        print(json.dumps(plan, indent=2)); return
    if args.run and not args.opportunistic:
        assert args.exclusive_clock_window_confirmed and args.clock_window_note.strip(), 'Confirm the entire exclusive clock window before --run'
    assert sys.platform.startswith('linux')
    if args.run:assert not args.out_dir.exists()
    manifest = json.loads(args.manifest.read_text())
    assert manifest['status'] == 'STATIC_PREDICATE_PATCH_PASS_RUNTIME_PENDING'
    assert manifest['GPU_launches'] == 0
    reference = json.loads((args.old_dir/'binary_audit.json').read_text())['ldred32']['function']
    variants = {(row['parent_arm'],row['policy']):row for row in manifest['variants']}
    assert len(variants) == 9 and set(variants)=={(parent,policy) for parent in ('native_publication_control','softmax_oneadd','softmax_bypass') for policy in ('native','skip','execute')}
    base_path=Path(manifest['build_manifest'])
    assert sha(base_path.read_bytes())==manifest['build_manifest_sha256']
    base=json.loads(base_path.read_text())
    assert base['status'].startswith('COMPILED_ONLY_STATIC_ROLE_COUNTS_PASS')
    base_hashes={row['arm']:row['executable_sha256'] for row in base['arms']}
    from prepare_recompiled_corr_policy import parse_sections,encode
    texts = {}
    for row in variants.values():
        assert row['arm']==row['parent_arm']+'_corr_'+row['policy']
        assert row['original_sha256']==base_hashes[row['parent_arm']]
        assert sha(Path(row['executable']).read_bytes()) == row['sha256']
        entry = row['functions'][reference]
        words = (args.manifest.parent/entry['text_filename']).read_bytes()
        assert len(words) == entry['bytes'] and sha(words) == entry['text_sha256'] and len(words)%16 == 0
        texts[row['arm']] = words
        sass_path=Path(row['executable']).with_suffix('.sass')
        sections=parse_sections(sass_path.read_text())
        assert encode(sections[reference])==words, 'SASS does not describe the exact gated function'
        assert not any('GLOBALTIMER' in instruction['asm'].upper() for instruction in sections[reference]), 'Never profile a globaltimer-instrumented kernel with NCU'
        assert all(row[key] for key in ('unselected_functions_unchanged','all_other_file_bytes_identical',
                                        'embedded_ptx_identical','resources_identical','controls_identical'))
    gate_hashes = check_gates(manifest, sha(args.manifest.read_bytes()), args.gates_dir, texts, reference)
    if args.check_only:
        print(json.dumps(dict(status='PASS_CPU_GATES_AND_TIMER_FREE_SASS',GPU_launches=0,plan=plan,
                              gate_sha256=gate_hashes,manifest_sha256=sha(args.manifest.read_bytes()),verified_arms=9),indent=2));return
    out=args.out_dir.resolve(); out.mkdir(parents=True)
    sys.path.insert(0,str(args.old_dir))
    from run_ablation import gpu_state, process_identity
    from run_p32_full import monitored_run_now
    from run_keep_score_load_nop import clock_state
    from run_softmax_bypass import output_digest
    from prepare_ordinary_counter_run import read_raw_csv
    env=dict(os.environ,FA_OUTPUT_DIGEST='1')
    for name in ('CUDA_DISABLE_PTX_JIT','CUDA_FORCE_PTX_JIT','FA_UNIFORM_DUMP_PREFIX'):env.pop(name,None)
    initial_clock=clock_state()
    write_json(out/'started.json',dict(plan=plan,gate_sha256=gate_hashes,manifest_sha256=sha(args.manifest.read_bytes()),
        clock_window_note=args.clock_window_note,clock_power_initial=initial_clock,gpu_initial=gpu_state(),time=time.time()))
    rows=[]; group_digests={}
    try:
        help_text=subprocess.check_output([args.ncu,'--help'],text=True)
        (out/'ncu.help.txt').write_text(help_text)
        assert '--config-file' in help_text
        if args.pipeline_boost_state!='omit':assert '--pipeline-boost-state' in help_text
        for parent,policy in selected:
            row=variants[parent,policy]; key='compute_h16_q170100_'+row['arm']; prefix=out/key
            command=ncu_command(args,row,prefix,help_text)
            def monitor(*positional):
                state=gpu_state(*positional); state['clock_power_config']=clock_state()
                if args.opportunistic:
                    if state['clock_power_config']['value']!=initial_clock['value']:
                        write_json(prefix.with_suffix('.configuration_change.json'),dict(initial=initial_clock,observed=state))
                        raise AssertionError('Configured clock/power changed during single-arm observation; stop own collection')
                if prefix.with_suffix('.log').exists():
                    text=prefix.with_suffix('.log').read_text()
                    announced=[int(x) for x in re.findall(r'(\d+)\s+passes?\b',text)]
                    assert not announced or max(announced)<=5, 'NCU announced more than five passes; stop current series'
                return state
            monitored_run_now(command,prefix,env,600,gpu_state=monitor,process_identity=process_identity)
            log=prefix.with_suffix('.log').read_text()
            profiled=[line for line in log.splitlines() if '==PROF== Profiling' in line]
            assert len(profiled)==1
            passes=re.findall(r'(\d+)\s+passes?\b',profiled[0]); assert len(passes)==1 and 1<=int(passes[0])<=5
            report=prefix.with_suffix('.ncu-rep').read_bytes(); words=texts[row['arm']]
            assert report.count(words)==1
            assert all(report.count(other)==0 for other in texts.values() if other!=words)
            raw=subprocess.check_output([args.ncu,'--config-file','off','--import',str(prefix.with_suffix('.ncu-rep')),
                                         '--page','raw','--csv','--print-units','base'],text=True)
            prefix.with_suffix('.csv').write_text(raw)
            values,units=read_raw_csv(prefix.with_suffix('.csv'))
            assert 'ResidualMask' in values['Kernel Name'] and 'VariableLength' not in values['Kernel Name']
            for metric in METRICS:
                assert metric in values and math.isfinite(float(values[metric].replace(',',''))), ('Missing/unusable ordinary metric',metric)
            assert integer(values['profiler__replayer_passes'])==int(passes[0])
            model=logical_tmem(parent,policy)
            digests=output_digest(log)
            record=dict(key=key,parent_arm=parent,policy=policy,arm=row['arm'],passes=int(passes[0]),
                exact_module=True,function=reference,function_text_sha256=sha(words),report_sha256=sha(report),
                metrics={m:values[m] for m in METRICS},units={m:units[m] for m in METRICS},
                digests=digests,logical_tmem_model=model,
                model_to_raw=model_comparison(model,integer(values[READ]),integer(values[WRITE])),
                diagnostic_duration_only=True,command=command)
            record['observation']=dict(mode=plan['mode'],scope='whole NCU process including warmup and replay; not exact kernel boundaries',
                foreign_policy='stop own process group if observed',configuration_change_policy='stop own group' if args.opportunistic else 'record',
                configured_clock_power_initial=initial_clock,entire_exclusive_window_claimed=not args.opportunistic,
                telemetry=prefix.with_suffix('.telemetry.jsonl').name,
                limitation='Discrete sampling can miss short activity or changes; no clean timing or proof of exclusivity')
            rows.append(record);write_json(out/'runs.json',rows)
            assert integer(values[OPS])==EXPECTED_OPS, 'FP8 work differs from padded tile model'
            assert integer(values[INST])==EXPECTED_INST, 'Tensor instruction work differs from tile model'
            group='oneadd' if parent=='softmax_oneadd' else 'native_skip' if policy=='skip' else 'native_valid'
            if group in group_digests:assert digests==group_digests[group], 'Matched correction-policy output changed'
            else:group_digests[group]=digests
            print('RECORDED',key,'passes',passes[0],flush=True)
        deltas=forced_deltas(rows)
        write_json(out/'complete.json',dict(status='PASS_SINGLE_ARM' if args.single_arm else 'PASS',processes=len(rows),all_fp8_ops=EXPECTED_OPS,all_tensor_instructions=EXPECTED_INST,
            all_mma_work_identical=len(rows)>1,all_observed_match_expected_mma_work=True,
            SourceCounters=False,globaltimer=False,forced_policy_tmem_deltas=deltas,
            timing='Counter collection duration is not clean performance',
            limitation='TC active is an aggregate hardware activity fraction, not asynchronous MMA issue-span duration or achieved FLOP utilization; TMEM model ratios do not redefine official raw units.'))
    except BaseException as error:
        write_json(out/'stopped.json',dict(status='ISOLATED_STOPPED',reason=repr(error),traceback=traceback.format_exc(),
                                          retained_rows=len(rows),automatic_retry=False,time=time.time()))
        raise


if __name__=='__main__':main()
