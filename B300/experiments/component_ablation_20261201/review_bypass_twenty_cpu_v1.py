"""Independent CPU review of the final four smoke/four identity/eight perf/four counters."""
from collections import Counter
from pathlib import Path
import hashlib
import json
import sqlite3
import sys

P=Path(__file__).resolve().parent
sys.path.insert(0,str(P.parent/'ldred_model_20261127'))
from prepare_lp_correction_patch import parse_sections,parse_ncu,canonical,encode
from extract_lp_ncu_cubin import extract
from prepare_ordinary_counter_run import read_raw_csv
from run_own_h40_opportunistic import process_assessment

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def digest(raw):return hashlib.sha256(raw).hexdigest()
def load(p):return json.loads(Path(p).read_text())
def num(x):return float(x.replace(',',''))
def save(p,v):Path(p).write_text(json.dumps(v,indent=2,allow_nan=False)+'\n')
KEEP='oneadd_keep_loads';ZERO='oneadd_zero_bypass_score'
OPS='sm__ops_path_tensor_op_utcqmma_src_fp8_dst_fp32_sparsity_off.sum'
INST='sm__inst_executed_pipe_tensor.sum'
READ='sm__mem_tensor_reads_op_ldt.sum';WRITE='sm__mem_tensor_writes_op_stt.sum'
TC='sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'
TM='sm__mem_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'

def main():
    out=P/'lp_bypass_twenty_independent_review_v1';assert not out.exists();out.mkdir()
    manifest_path=P/'lp_bypass_guard_artifacts_v1/manifest.json';manifest=load(manifest_path)
    assert manifest['broader_constant_P_diagnostic'] and manifest['strict_ADD_pack_retained'] is False
    variant={(x['parent_arm'],x['policy']):x for x in manifest['variants']};bodies={}
    for arm in (KEEP,ZERO):
        for policy in ('skip','execute'):
            v=variant[arm,policy];cube=Path(v['cubin']);assert sha(cube)==v['sha256']
            body=next(iter(parse_sections(cube.with_suffix('.sass').read_text()).values()));words=encode(body)
            assert cube.read_bytes().count(words)==1 and digest(words) in v['full_function_sha256'].values()
            bodies[arm,policy]=(body,words,cube.read_bytes())
    records=[];by={};source_hashes={}
    cases=[]
    for arm in (KEEP,ZERO):
        for policy in ('skip','execute'):
            cases+=[('smoke',arm,policy,8193),('identity',arm,policy,8193)]
            cases +=[('perf',arm,policy,s) for s in (170100,510300)]
        cases +=[('counter',arm,'skip',s) for s in (170100,510300)]
    assert len(cases)==20
    for phase,arm,policy,s in cases:
        suffix=f'_{s}' if phase in ('perf','counter') else ''
        folder=P/f'lp_bypass_guard_{phase}_{arm}_{policy}{suffix}_v1'
        name={'smoke':'smoke.json','identity':'identity.json','perf':'result.json','counter':'result.json'}[phase]
        path=folder/name;r=load(path);worker_path=folder/'worker/run.json';worker=load(worker_path)
        source_hashes[str(path)]=sha(path);source_hashes[str(worker_path)]=sha(worker_path)
        assert r['worker_json_sha256']==sha(worker_path) and r['provenance']==worker['provenance']
        assert r['provenance']['patch_manifest_sha256']==sha(manifest_path)
        assert r['parent_arm']==arm and r['policy']==policy and r['sequence']==s
        assert r['finite'] and r['repeat_bitwise_equal'] and r['bitwise_equal_to_source_baseline']
        assert r['correct_FA_claim'] is False and r['strict_ADD_pack_retained'] is False
        body,words,cube=bodies[arm,policy]
        actual,_=extract((folder/'worker/selected_current_shape.o').read_bytes());assert actual==cube
        assert r['selected_cubin_sha256']==digest(cube) and r['provenance']['function_sha256']==digest(words)
        assert sha(folder/'worker/source_current_shape.cubin')==r['provenance']['parent_cubin_sha256']
        for key in ('smoke_gate','identity_gate'):
            gate=r.get(key)
            if gate:assert sha(gate['path'])==gate['sha256']
        raw=[json.loads(x) for x in (folder/'profile/telemetry.jsonl').read_text().splitlines()]
        reassessed=json.loads(json.dumps(process_assessment([x for x in raw if x['stage']=='process'],load(folder/'profile/process_events.json'))))
        assert reassessed==r['observation']
        assert r['eligible_for_observed_gap_comparison'] and reassessed['foreign']==[]
        detail=dict(phase=phase,arm=arm,policy=policy,sequence=s,result=str(path),result_sha256=sha(path),
            whole_selected_host_cubin_verified=True,selected_function_sha256=digest(words),selected_cubin_sha256=digest(cube),
            original_labels=reassessed['labels'],original_eligible=r['eligible_for_observed_gap_comparison'],raw_classification_reproduced=True)
        if phase in ('identity','counter'):
            report=Path(r['ncu_report']);assert sha(report)==r['report_sha256'] and report.read_bytes().count(words)==1
            sass,_=parse_ncu((folder/'kernel_sass.txt').read_text());assert [canonical(x['asm']) for x in sass]==[canonical(x['asm']) for x in body]
            vals,units=read_raw_csv(folder/'capture.csv');assert all(vals[k]==v and units[k]==r['units'][k] for k,v in r['metrics'].items())
            assert int(vals['profiler__replayer_passes'].replace(',',''))==r['replay_passes']
            detail.update(actual_NCU_full_function_words_verified=True,actual_NCU_all_source_instructions_verified=True,raw_CSV_metrics_units_verified=True,
                report_sha256=sha(report),replay_passes=r['replay_passes'])
        if phase=='perf':
            assert worker['warmup']==10 and worker['captured_forward_calls']==2 and worker['post_capture_same_as_setup']
            db=Path(r['sqlite']);assert sha(db)==r['sqlite_sha256']
            with sqlite3.connect(f'file:{db.as_posix()}?mode=ro',uri=True) as con:
                names=dict(con.execute('select id,value from StringIds'))
                rows=con.execute('select start,end,demangledName,gridX,gridY,gridZ,blockX,blockY,blockZ,registersPerThread,staticSharedMemory,dynamicSharedMemory from CUPTI_ACTIVITY_KIND_KERNEL order by start').fetchall()
            assert len(rows)==2 and all('FlashAttentionForwardSm100' in names[x[2]] for x in rows)
            assert [(x[1]-x[0])/1e6 for x in rows]==r['samples_ms']
            assert min(r['samples_ms'])==r['observed_best_ms']==r['best_ms']
            assert [list(x) for x in rows]==r['raw_kernel_records']
            detail.update(samples_ms=r['samples_ms'],best_ms=r['best_ms'],actual_resources=[list(x[3:]) for x in rows])
        if phase=='counter':
            m=r['metrics'];c=40*((s+255)//256);n=(s+127)//128;steps=c*n
            assert int(m[OPS])==16777216*steps and int(m[INST])==16*steps
            assert r['logical_double_Q_tiles']==c and r['KV_steps']==n
            assert r['units']['gpu__time_duration.sum'] in ('ns','nsecond') and r['units']['sm__cycles_elapsed.avg']=='cycle'
            elapsed=num(m['sm__cycles_elapsed.avg'])*148/steps
            normalized_tc=elapsed*num(m[TC])/100;normalized_tmem=elapsed*num(m[TM])/100
            freq=num(m['sm__cycles_elapsed.avg'])/(num(m['gpu__time_duration.sum'])*1e-9)/1e6
            assert abs(freq-r['average_SM_cycles_over_duration_MHz'])<1e-8
            detail.update(metrics=m,units=r['units'],logical_double_Q_tiles=c,KV_steps=n,SM_count=148,
                elapsed_SM_cycles_per_logical_double_Q_KV_step=elapsed,
                estimated_tensor_active_SM_cycles_per_step=normalized_tc,
                estimated_tensor_memory_active_SM_cycles_per_step=normalized_tmem,
                active_cycle_estimate_rounding_bound_from_pct_2decimal=elapsed*0.00005,
                average_SM_cycles_over_duration_MHz=freq,
                interpretation='Active-cycle estimates multiply reported two-decimal percentages by averaged elapsed cycles; not separately measured exclusive per-instruction service times.')
        records.append(detail);by[phase,arm,policy,s]=detail
    comparisons=[]
    for s in (170100,510300):
        k=by['counter',KEEP,'skip',s];z=by['counter',ZERO,'skip',s];km=k['metrics'];zm=z['metrics']
        c=k['logical_double_Q_tiles'];n=k['KV_steps'];removed=int(km[READ])-int(zm[READ]);predicted=512*c*(n-1)
        assert removed==predicted and km[WRITE]==zm[WRITE] and km[OPS]==zm[OPS] and km[INST]==zm[INST]
        row=dict(sequence=s,actual_FP8_ops=int(km[OPS]),tensor_instruction_count=int(km[INST]),STT_raw_unchanged=int(km[WRITE]),
            LDT_raw_keep=int(km[READ]),LDT_raw_zero=int(zm[READ]),LDT_raw_removed=removed,LDT_raw_reduction_percent=100*removed/int(km[READ]),
            expected_score_bulk_logical_bytes_removed=131072*c*(n-1),empirical_bulk_counter_divisor=256,predicted_raw_delta=predicted,
            raw_delta_matches_bulk_score_load_prediction=True,raw_delta_scope='Differential bulk x32 relation only; not a general scalar-statistics byte conversion or proof of physical traffic units.',
            elapsed_cycle_reduction_percent=100*(1-num(zm['sm__cycles_elapsed.avg'])/num(km['sm__cycles_elapsed.avg'])),
            diagnostic_NCU_time_reduction_percent=100*(1-num(zm['gpu__time_duration.sum'])/num(km['gpu__time_duration.sum'])),
            average_SM_frequency_change_percent=100*(z['average_SM_cycles_over_duration_MHz']/k['average_SM_cycles_over_duration_MHz']-1),
            estimated_TMEM_active_cycle_reduction_percent=100*(1-z['estimated_tensor_memory_active_SM_cycles_per_step']/k['estimated_tensor_memory_active_SM_cycles_per_step']),
            perf_by_fixed_policy={})
        for policy in ('skip','execute'):
            kp=by['perf',KEEP,policy,s];zp=by['perf',ZERO,policy,s]
            row['perf_by_fixed_policy'][policy]=dict(keep_best_ms=kp['best_ms'],constant_P_best_ms=zp['best_ms'],time_reduction_percent=100*(1-zp['best_ms']/kp['best_ms']),speedup=kp['best_ms']/zp['best_ms'])
        comparisons.append(row)
    smoke=load(manifest['source_smoke']);static={name:{k:v for k,v in smoke[key].items() if k!='region'} for name,key in [(KEEP,'control_softmax_loop'),(ZERO,'bypass_softmax_loop')]}
    for name in (KEEP,ZERO):
        parent=manifest['parents'][name];b=next(iter(parse_sections(Path(parent['cubin']).with_suffix('.sass').read_text()).values()))
        info=static[name];region=[x for x in b if info['start_pc']<=x['pc']<=info['backedge_pc']]
        assert dict(Counter(x['asm'].split()[1] if x['asm'].startswith('@') else x['asm'].split()[0] for x in region))==info['opcode_counts']
    assert all(sha(path)==value for path,value in source_hashes.items())
    report=dict(status='PASS_INDEPENDENT_CPU_FINAL_BYPASS_TWENTY_REVIEW',GPU_launches=0,auditor_sha256=sha(__file__),original_files_unchanged=True,
        cases=len(records),records=records,comparisons=comparisons,actual_steady_static_structure=static,
        limitations=['Constant-P source recompilation removes steady score loads AND all 128 scalar adds AND most FP8 packing; it also changes operand values, dependencies, and schedule. Not a pure TMEM latency experiment.',
            'Fixed O skip/execute comparisons exclude changing O skip rate as the sole explanation, but do not make the two policies additive independent costs.',
            'TMEM active encompasses mixed tensor-memory activity and overlap; cannot treat its percentage or normalized estimate as isolated LDTM service time.',
            'Frequency and power/operand switching can accompany the diagnostic; use cycles and time separately. No correct-FA speed claim.',
            'Two NSYS samples per arm use the minimum; process telemetry labels remain sampled evidence, not exclusive GPU proof.'])
    save(out/'review.json',report)
    print(json.dumps(dict(status=report['status'],cases=20,comparisons=comparisons,counter_normalized=[{k:r[k] for k in ('arm','sequence','elapsed_SM_cycles_per_logical_double_Q_KV_step','estimated_tensor_active_SM_cycles_per_step','estimated_tensor_memory_active_SM_cycles_per_step','average_SM_cycles_over_duration_MHz')} for r in records if r['phase']=='counter']),indent=2))


if __name__=='__main__':main()
