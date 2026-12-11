"""CPU-only sparse timelines for native/oneadd x fixed O-correction policy.

This stage prepares and compiles timer-off/early/late parents. It never runs a
GPU executable and does not force policy at source level. Fresh instrumented
SASS guards require a separate review before a predicate-only policy patch.
"""
import argparse
from collections import Counter
import difflib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import prepare_allhw_exp as core
import prepare_timeline as tl
from prepare_softmax_bypass import role_counts

P = Path(__file__).resolve().parent
MAIN = 'collective/' + tl.MAIN_NAME
LOAD = 'collective/' + tl.LOAD_NAME


def combo_main(original):
    text = tl.patch_main(original)
    # Actual body execution, not the natural predicate: the guard will later
    # be forced in SASS. A reset happens every tile; a set occurs inside body.
    text = tl.once(text, 'MXFP8_TL_CORR_FLAG(t, m2_need_rescale);',
                   'MXFP8_TL_CORR_FLAG(t, false);  // reset actual-path flag before the guard')
    text = tl.once(text, '        MXFP8_TL_CORR(t, 6);',
                   '        MXFP8_TL_CORR_FLAG(t, true);  // actual body entry, never natural predicate\n'
                   '        MXFP8_TL_CORR(t, 6);')
    # Whole softmax/P-publication boundaries are shared across the two modes.
    # Do not invent an exp stage for oneadd or interpret these as arithmetic
    # instruction durations. Slots 3/4 are deliberately absent in both modes.
    for slot in (3, 4):
        needle = f'    MXFP8_TL_SM(stage, timeline_tile, {slot});'
        assert text.count(needle) == 1, (slot, text.count(needle))
        text = text.replace(needle, '    // Combo timeline omits native-only exp substage timestamp.', 1)
    start = text.index('#if defined(MXFP8_COMPONENT_SOFTMAX_MODE)\n    // P is E4M3')
    end = text.index('\n#else\n', start)
    body = text[start:end]
    body = tl.once(body, '\n    pipeline_s.consumer_wait(pipeline_s_consumer_state);',
        '\n    MXFP8_TL_SM(stage, timeline_tile, 0);\n'
        '    pipeline_s.consumer_wait(pipeline_s_consumer_state);\n'
        '    MXFP8_TL_SM(stage, timeline_tile, 1);')
    body = tl.once(body, '\n    cutlass::arch::NamedBarrier::arrive_and_wait(256, 2u);',
        '\n    cutlass::arch::NamedBarrier::arrive_and_wait(256, 2u);\n'
        '    MXFP8_TL_SM(stage, timeline_tile, 2);')
    body = tl.once(body, '    copy(tiled_tmem_store, component_p, tTMEM_STOREtS_x4);',
        '    MXFP8_TL_SM(stage, timeline_tile, 5);\n'
        '    copy(tiled_tmem_store, component_p, tTMEM_STOREtS_x4);')
    body = tl.once(body, '    cutlass::arch::fence_view_async_tmem_store();\n    pipeline_s.consumer_release(pipeline_s_consumer_state);',
        '    cutlass::arch::fence_view_async_tmem_store();\n'
        '    MXFP8_TL_SM(stage, timeline_tile, 6);\n'
        '    pipeline_s.consumer_release(pipeline_s_consumer_state);\n'
        '    MXFP8_TL_SM(stage, timeline_tile, 7);')
    body = tl.once(body, '    if (!is_g0 && !chain_first) {',
        '    MXFP8_TL_SM(stage, timeline_tile, 8);\n\n'
        '    if (!is_g0 && !chain_first) {')
    body = tl.once(body, '    if (final_call) {',
        '    MXFP8_TL_SM(stage, timeline_tile, 9);\n\n    if (final_call) {')
    return text[:start] + body + text[end:]


def header(first):
    result = tl.HEADER
    for key, value in dict(CTA_BASE=0, HEAD=0, BATCH=0, FIRST=first, COUNT=16, WARPS=1).items():
        result = result.replace('@' + key + '@', str(value))
    result = tl.once(result, '    g_tl2_corr_flag[int(blockIdx.x)-kTLCtaBase][warp][tile-kTLFirst] = 1u + unsigned(need);',
        '  {\n'
        '    // Volatile prevents merging reset/set into a natural-predicate store.\n'
        '    volatile unsigned* actual_flag = &g_tl2_corr_flag[int(blockIdx.x)-kTLCtaBase][warp][tile-kTLFirst];\n'
        '    *actual_flag = 1u + unsigned(need);\n'
        '  }')
    return result.replace('// 0 = no write, 1 = no rescale, 2 = rescale.',
                          '// 0 = no write, 1 = actual body not entered, 2 = actual body entered.')


def overlay(source, first):
    return {MAIN: combo_main(source[MAIN]), LOAD: tl.patch_load(source[LOAD]),
            tl.HOST_NAME: tl.patch_host(source[tl.HOST_NAME]), 'timeline_probe.hpp': header(first)}


def synchronization_counts(xs):
    ops = Counter(re.sub(r'^@!?\w+\s+', '', x['asm']).split()[0] for x in xs)
    return {op: n for op, n in ops.items() if op.startswith(('BAR.SYNC', 'SYNCS.', 'FENCE.', 'MEMBAR.', 'UTCBAR.'))}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--local-plan-only', action='store_true')
    mode.add_argument('--compile', action='store_true')
    ap.add_argument('--build-manifest', type=Path, default=P/'softmax_bypass_build/build_manifest.json')
    ap.add_argument('--snapshot', type=Path, default=P/'combo_timeline_source_snapshot')
    ap.add_argument('--work-dir', type=Path, default=Path('/tmp/b300_fa_combo_timeline_20261201'))
    ap.add_argument('--out-dir', type=Path, default=P/'combo_timeline_build')
    ap.add_argument('--build-dir', type=Path, default=Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8'))
    ap.add_argument('--cuobjdump', default='/usr/local/cuda/bin/cuobjdump')
    ap.add_argument('--include-bypass', action='store_true')
    args = ap.parse_args()
    if args.local_plan_only:
        manifest_path = args.snapshot/'build_manifest.json'
        src = args.snapshot
    else:
        assert sys.platform.startswith('linux')
        manifest_path = args.build_manifest.resolve()
        prior = json.loads(manifest_path.read_text())
        source_arm = next(r for r in prior['arms'] if r['arm']=='softmax_oneadd')
        src = Path(source_arm['executable']).parent/'src'
    prior = json.loads(manifest_path.read_text())
    assert prior['status'].startswith('COMPILED_ONLY_STATIC_ROLE_COUNTS_PASS')
    assert prior['score_loads_retained_in_both_probes'] is False, 'Use the existing simple-oneadd matrix, not KEEP64 consumers'
    original = {name:(src/name).read_text(encoding='utf-8') for name in (MAIN, LOAD, tl.HOST_NAME)}
    assert core.sha((src/MAIN).read_bytes()) == prior['overlay_sha256']
    generated = {first:overlay(original, first) for first in (8,128)}
    schema = dict(first_tiles=[8,128], tile_count=16, warp_samples=1, cta_peers=[0,1], head=0, batch=0,
        softmax_required_slots=[0,1,2,5,6,7,8,9], unused_softmax_slots=[3,4],
        softmax_labels={0:'S_wait_begin',1:'S_wait_return',2:'score_load_wait_and_group_barrier_return',
            5:'P_pack_or_constant_ready',6:'P_store_fence_issued',7:'S_release_issued',
            8:'row_sum_tail_program_boundary',9:'chain_and_correction_acquire_return'},
        correction_flag='Reset false every sampled tile, volatile true store inside actual body before event6; not natural need_rescale',
        source_added_pipeline_sync=0, interval_semantics='Controller/warp program intervals; QK/PV issue is not asynchronous MMA execution',
        perturbation='Each parent x correction policy x window requires its own timer-off/on paired comparison; never reuse old native 10%')
    if args.local_plan_only:
        print(json.dumps(dict(status='COMBO_SOURCE_OVERLAY_PASS_COMPILE_PENDING',GPU_launches=0,
            source_manifest_sha256=core.sha(manifest_path.read_bytes()),schema=schema,
            overlays={str(first):{name:core.sha(text.encode()) for name,text in files.items()}
                      for first,files in generated.items()}),indent=2))
        return
    work,out=args.work_dir.resolve(),args.out_dir.resolve()
    assert not work.exists() and not out.exists(), 'Use fresh directories; preserve earlier evidence'
    work.mkdir(parents=True);out.mkdir(parents=True)
    wanted=['native_publication_control','softmax_oneadd']+(['softmax_bypass'] if args.include_bypass else [])
    parents={r['arm']:r for r in prior['arms'] if r['arm'] in wanted}
    assert set(parents)==set(wanted)
    report=dict(status='COMPILING_CPU_ONLY',GPU_launches=0,parent_manifest=str(manifest_path),
        parent_manifest_sha256=core.sha(manifest_path.read_bytes()),schema=schema,source_edits=[],arms=[])
    save=lambda:core.write_json(out/'build_manifest.json',report)
    save()
    for parent, rec in parents.items():
        old_work=Path(rec['executable']).parent
        assert core.sha(Path(rec['executable']).read_bytes())==rec['executable_sha256']
        native=core.sass_sections(subprocess.check_output([args.cuobjdump,'--dump-sass',rec['executable']],text=True))
        assert {n:core.function_summary(xs)['text_sha256'] for n,xs in native.items()}=={
            n:f['text_sha256'] for n,f in rec['functions'].items()}
        for view,first,enabled in [('off',8,False),('early',8,True),('late',128,True)]:
            key=parent+'_'+view;private=work/key
            private.mkdir();shutil.copytree(old_work/'src',private/'src')
            for name,text in generated[first].items():
                dest=private/'src'/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(text,encoding='utf-8')
                if name in original:
                    (out/(key+'_'+Path(name).name+'.diff')).write_text(''.join(difflib.unified_diff(
                        original[name].splitlines(True),text.splitlines(True),fromfile=name,tofile='combo/'+name)),encoding='utf-8')
            for entry in prior['include_response_files']:
                path=Path(entry['isolated']);assert core.sha(path.read_bytes())==entry['isolated_sha256']
                (private/path.relative_to(old_work)).write_text(path.read_text().replace(str(old_work),str(private)))
            commands={label:[token.replace(str(old_work),str(private)) for token in rec[label+'_command']]
                      for label in ('compile','link')}
            assert '-DMXFP8_TIMELINE_PROBE' not in commands['compile']
            if enabled:commands['compile'].insert(1,'-DMXFP8_TIMELINE_PROBE')
            row=dict(arm=key,parent_arm=parent,view=view,first_tile=first,tile_count=16,timer_enabled=enabled,
                parent_executable=rec['executable'],parent_sha256=rec['executable_sha256'],commands=commands,
                work_dir=str(private),source_sha256={n:core.sha((private/'src'/n).read_bytes()) for n in generated[first]})
            report['arms'].append(row);save()
            for label,cmd in commands.items():core.run_logged(cmd,args.build_dir,out/(key+'.'+label+'.log'))
            exe=private/Path(rec['executable']).name
            text=subprocess.check_output([args.cuobjdump,'--dump-sass',str(exe)],text=True)
            (out/(key+'.sass')).write_text(text);actual=core.sass_sections(text)
            assert set(actual)==set(native)
            row.update(executable=str(exe),sha256=core.sha(exe.read_bytes()),functions={n:core.function_summary(xs) for n,xs in actual.items()})
            same=all(core.device_words(actual[n])==core.device_words(native[n]) for n in native)
            row['all_device_words_identical_to_parent']=same
            if not enabled:assert same,'Timer-off must preserve every parent device word'
            row['role_audit']={}
            for n,xs in actual.items():
                if 'Sm100FmhaFwdMainloopTmaWarpspecializedMxfp8' not in n:continue
                old_counts,new_counts=role_counts(native[n]),role_counts(xs)
                for field in ('QK_MMA','PV_MMA','scale_UTCCP','TMA_load','TMA_output_store','all_MMA','LDRED'):
                    assert old_counts[field]==new_counts[field],('Required role work changed',key,n,field)
                row['role_audit'][n]=dict(parent_counts=old_counts,counts=new_counts,
                    parent_sync=synchronization_counts(native[n]),sync=synchronization_counts(xs),
                    static_sync_counts_equal=synchronization_counts(native[n])==synchronization_counts(xs))
            (out/(key+'.resources')).write_bytes(subprocess.check_output([args.cuobjdump,'--dump-resource-usage',str(exe)]))
            save()
        assert core.sha(Path(rec['executable']).read_bytes())==rec['executable_sha256']
    report['status']='COMPILED_TIMER_OFF_WORDS_IDENTICAL_INSTRUMENTED_GUARD_AUDIT_PENDING'
    report['required_next_gates']=['Actual-path reset before guard and true flag store inside rescale body; check SASS, not source only',
        'Certify instrumented correction guards separately; retain wait/release and patch predicate only',
        'Timer-off fixed-policy device words must match corresponding already audited matrix variants',
        'Runtime smoke, expected policy flags, per-combination/per-window perturbation, then local timeline interpretation']
    save();print('COMBO_TIMELINE_CPU_COMPILED_NO_GPU',out)


if __name__=='__main__':main()
