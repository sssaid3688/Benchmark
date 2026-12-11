"""Re-import existing NCU reports on CPU, preserve raw labels, archive evidence."""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile

P=Path(__file__).resolve().parent
sys.path.insert(0,str(P.parent/'ldred_model_20261127'))
from prepare_lp_correction_patch import parse_sections,parse_ncu,canonical,encode
from prepare_ordinary_counter_run import read_raw_csv
from extract_lp_ncu_cubin import extract
from run_own_h40_opportunistic import process_assessment

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def digest(raw):return hashlib.sha256(raw).hexdigest()
def load(p):return json.loads(Path(p).read_text())
def save(p,v):Path(p).write_text(json.dumps(v,indent=2,allow_nan=False)+'\n')
def number(x):return float(x.replace(',',''))

def main():
    out=P/'lp_oneadd_memory_independent_audit_v2';assert not out.exists();out.mkdir()
    manifest_path=P/'lp_source_guard_artifacts_v1/manifest.json';manifest=load(manifest_path)
    variant=next(x for x in manifest['variants'] if x['parent_arm']=='oneadd_keep_loads' and x['policy']=='skip')
    cube=Path(variant['cubin']);rawcube=cube.read_bytes();assert sha(cube)==variant['sha256']
    body=next(iter(parse_sections(cube.with_suffix('.sass').read_text()).values()));words=encode(body)
    assert digest(words)=='3d53bbbff2373e4d169d20e0ff2cf116ef2ac390bf1342e1d5d64ee18a3f2193' and rawcube.count(words)==1
    before={};rows=[];dirs=[]
    for group in ('traffic','smem'):
        for s in (170100,510300):
            directory=P/f'lp_source_guard_memory_oneadd_skip_{group}_{s}_v1';dirs.append(directory)
            files=[p for p in directory.rglob('*') if p.is_file()]
            before.update({str(p.relative_to(P)):dict(bytes=p.stat().st_size,sha256=sha(p)) for p in files})
            result=load(directory/'result.json');worker=load(directory/'worker/run.json')
            assert result['status']=='RECORDED_EXACT_SOURCE_GUARD_MEMORY'
            assert result['provenance']['patch_manifest_sha256']==sha(manifest_path)
            assert result['provenance']['selected_cubin_sha256']==variant['sha256']
            assert result['function_sha256']==result['provenance']['function_sha256']==digest(words)
            assert result['worker_json_sha256']==sha(directory/'worker/run.json')
            assert result['log_sha256']==sha(directory/'profile/run.log')
            assert result['provenance']==worker['provenance']
            assert worker['finite'] and worker['repeat_bitwise_equal'] and worker['bitwise_equal_to_source_baseline']
            assert worker['post_capture_finite'] and worker['post_capture_same_as_setup']
            assert worker['warmup']==10 and worker['captured_forward_calls']==2 and worker['sequence']==s
            selected,_=extract((directory/'worker/selected_current_shape.o').read_bytes());assert selected==rawcube
            assert sha(directory/'worker/source_current_shape.cubin')==result['provenance']['parent_cubin_sha256']
            for key in ('smoke_gate','identity_gate'):
                gate=result[key];assert sha(gate['path'])==gate['sha256']
            report=Path(result['ncu_report']);assert sha(report)==result['report_sha256'] and report.read_bytes().count(words)==1
            target=out/directory.name;target.mkdir();ncu=result['command'][0]
            source=subprocess.check_output([ncu,'--config-file','off','--import',str(report),'--page','source','--print-source','sass'],text=True)
            (target/'source_reexport.txt').write_text(source);actual,_=parse_ncu(source)
            assert [canonical(x['asm']) for x in actual]==[canonical(x['asm']) for x in body]
            assert 'GLOBALTIMER' not in source.upper()
            with (target/'raw_reexport.csv').open('w') as stream,(target/'raw_reexport.log').open('w') as err:
                subprocess.run([ncu,'--config-file','off','--import',str(report),'--page','raw','--csv','--print-units','base'],stdout=stream,stderr=err,check=True)
            metrics,units=read_raw_csv(target/'raw_reexport.csv')
            assert all(metrics[k]==v and units[k]==result['units'][k] for k,v in result['metrics'].items())
            assert int(metrics['profiler__replayer_passes'].replace(',',''))==result['replay_passes']
            rawtelemetry=[json.loads(line) for line in (directory/'profile/telemetry.jsonl').read_text().splitlines()]
            process=[x for x in rawtelemetry if x['stage']=='process'];events=load(directory/'profile/process_events.json')
            reassessed=json.loads(json.dumps(process_assessment(process,events)))
            assert reassessed==result['observation']
            baseline_dir=P/f'lp_ncu_memory_{group}_{s}_v1';baseline=load(baseline_dir/'result.json')
            baseline_report=baseline_dir/'capture.ncu-rep';assert sha(baseline_report)==baseline['report_sha256']
            baseline_sass,_=parse_ncu((baseline_dir/'kernel_sass.txt').read_text())
            # NCU text carries assembly only; the frozen actual baseline body
            # binds both its complete machine words and the reported assembly.
            original=next(iter(parse_sections((P/'lp_ncu_extracted_elf_cpu_v1/baseline.sass').read_text()).values()))
            original_words=encode(original);assert digest(original_words)=='53669f419badbb2cda14d2b69a4c503b7a531083a3596abd4a33af624b5b44d2'
            assert baseline_report.read_bytes().count(original_words)==1
            assert [canonical(x['asm']) for x in baseline_sass]==[canonical(x['asm']) for x in original]
            reference=out/'historical_native_references'/baseline_dir.name;reference.parent.mkdir(exist_ok=True)
            shutil.copytree(baseline_dir,reference)
            comparisons={key:dict(native=baseline['metrics'][key],oneadd=result['metrics'][key],equal=baseline['metrics'][key]==result['metrics'][key],
                percent_change=(number(result['metrics'][key])/number(baseline['metrics'][key])-1)*100 if number(baseline['metrics'][key]) else None) for key in result['metrics']}
            exact=[key for key in comparisons if any(t in key for t in ('pipe_tma','tmain_requests','op_tma_ld','op_tma_st','op_utccp','op_utcmma'))]
            assert exact and all(comparisons[key]['equal'] for key in exact)
            seconds=number(result['metrics']['gpu__time_duration.sum'])*1e-9;assert result['units']['gpu__time_duration.sum'] in ('ns','nsecond')
            row=dict(directory=directory.name,group=group,shape=[1,40,s,128],GPU_launches=0,source_NCU_reimport_CPU_only=True,
                whole_function_words_occurrences_in_report=1,whole_function_sha256=digest(words),selected_cubin_sha256=sha(cube),report_sha256=sha(report),
                selected_host_cubin_exact=True,NCU_source_matches_all_instructions=True,NCU_csv_metrics_and_units_match=True,
                original_observation=result['observation'],raw_classification_reproduced_exact=True,original_eligible=result['eligible_for_observed_gap_comparison'],
                original_raw_telemetry_sha256=sha(directory/'profile/telemetry.jsonl'),replay_passes=result['replay_passes'],
                native_reference_directory=baseline_dir.name,native_original_observation=baseline['observation'],native_function_words_identity_verified=True,
                metrics=result['metrics'],units=result['units'],comparisons=comparisons,exact_work_counters=exact,
                average_SM_cycles_over_duration_MHz=result['average_SM_cycles_over_duration_MHz'])
            if group=='traffic':row['measured_DRAM_TBps_during_NCU_selected_kernel']=number(result['metrics']['dram__bytes.sum'])/seconds/1e12
            rows.append(row);save(out/'partial.json',rows)
            print(json.dumps(dict(directory=directory.name,status='CPU_IDENTITY_METRICS_RAW_CLASSIFIER_PASS',exact_work_counters=exact,labels=result['observation']['labels'])),flush=True)
    assert all(sha(P/rel)==value['sha256'] for rel,value in before.items())
    summary=dict(status='PASS_CPU_INDEPENDENT_ONEADD_MEMORY_AUDIT',GPU_launches=0,auditor_sha256=sha(__file__),source_files_unchanged=True,
        selected_function_sha256=digest(words),selected_cubin_sha256=sha(cube),rows=rows,
        limitations=['Historical native memory reference uses original LD.RED/native O policy; oneadd is ordinary-load/fixed skip with changed softmax math. This is not a perfectly matched whole-program causal pair.',
            'Short native references retain PROCESS_ACTIVITY_OBSERVATION_UNKNOWN, without relabeling or timing-clean claims.',
            'Equal TMA/UTCCP/MMA wavefront counts do not imply equal L2 or HBM bytes. Actual DRAM traffic changes substantially for the long shape.',
            'NCU durations and rates are diagnostic replay measurements, not the separate NSYS best timing; wavefront counts are not automatically exclusive service cycles.'])
    save(out/'summary.json',summary);save(out/'original_source_file_hashes.json',before)
    archive=P/'lp_oneadd_memory_four_independent_v1.tar.gz';assert not archive.exists()
    with tarfile.open(archive,'w:gz',compresslevel=6) as tar:
        for directory in dirs+[out]:tar.add(directory,arcname=directory.name)
    allfiles={}
    for directory in dirs+[out]:
        allfiles.update({str(p.relative_to(P)):dict(bytes=p.stat().st_size,sha256=sha(p)) for p in directory.rglob('*') if p.is_file()})
    save(archive.with_suffix(archive.suffix+'.json'),dict(archive=archive.name,bytes=archive.stat().st_size,sha256=sha(archive),file_count=len(allfiles),files=allfiles))
    print(json.dumps(dict(status=summary['status'],archive=str(archive),archive_sha256=sha(archive),files=len(allfiles)),indent=2),flush=True)


if __name__=='__main__':main()
