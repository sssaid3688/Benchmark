"""Audit the withdrawn composite calibration and preserve all raw evidence."""
from pathlib import Path
import hashlib,json,re,subprocess,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
alive=subprocess.run(['pgrep','-af','[r]un_ready_wait|[/]ready_wait_(test|try|unroll_[0-9]+_try)'],capture_output=True,text=True)
assert alive.returncode==1 and not alive.stdout,alive.stdout
pair=json.loads((p/'ready_wait_mode_summary.json').read_text());held=json.loads((p/'ready_wait_unroll_summary.json').read_text())
assert pair['ordinary_launches']==964 and held['ordinary_launches']==726
assert pair['all_counter_outputs_match'] and held['all_full_output_counts_and_stamps_passed']
assert not held['all_frozen_checks_passed']
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
old=(p/'latency_microbench.sass').read_text()
section=next(x for x in old.split('Function : ')[1:] if x.splitlines()[0].strip()=='_Z5probeIL9Primitive2ELi1EEvPjPmij')
xs=parse(section);tries=[x for x in xs if '.TRYWAIT' in x['asm']];tests=[x for x in xs if 'PHASECHK' in x['asm'] and '.TRYWAIT' not in x['asm']]
sleeps=[x for x in xs if 'NANOSLEEP.SYNCS' in x['asm']]
assert len(tries)==len(tests)==len(sleeps)==64
assert all(x['asm'].startswith('@!') for x in tests+sleeps)
native=parse((p/'ldred32.sass').read_text());controller=[x for x in native if 0x2820<=x['pc']<0x3530 and 'PHASECHK' in x['asm']]
assert [x['pc'] for x in controller]==[0x2870,0x2e00,0x2f60,0x2fa0]
assert all(x['asm'].startswith('SYNCS.PHASECHK.TRANS64.TRYWAIT') for x in controller)
fit=json.loads((p/'latency_microbench_try0.fit.json').read_text())
point=next(r for r in fit if r['op']=='READY_MBAR_WITH_SELP' and r['ilp']==1 and r['warps']==1)
assert point['slope']==72.28125
record=dict(status='61-cycle single-check transfer WITHDRAWN;38-cycle full prospective model REJECTED',
            withdrawn_ready_check_cycles=61,old_composite_cycles_per_step=point['slope'],
            old_per_step_static_operations=['TRYWAIT','predicated NANOSLEEP.SYNCS','predicated PHASECHK','SELP/address feedback'],
            old_counts=dict(trywait=64,predicated_test=64,predicated_nanosleep=64),
            old_example=xs[xs.index(tries[0]):xs.index(tries[0])+4],native_controller_single_checks=controller,
            independent_ready_stream_per_step_approximately=42.22,new_ready_delay_accepted=False,
            prospective_candidate=38,prospective_holdouts_passed=False,
            prescribed_current_model_action='Relax unknown ready_check to0 and recompute all dependent cuts from original graph; never reuse61-derived cuts.',
            valid_new_ordinary_launches=1690,all_new_output_counts_verified=True,full_FA_timing_used=False,
            exact_causal_breakdown_of_old_extra_cost_claimed=False,
            primary_semantic_reference='https://docs.nvidia.com/cuda/parallel-thread-execution/index.html#parallel-synchronization-and-communication-instructions-mbarrier-test-wait-mbarrier-try-wait',
            note='Different probe scaffolds are not a controlled decomposition of the old extra cost. The single-check transfer was unsupported; no universal hardware latency is declared.')
(p/'ready_check_retraction.json').write_text(json.dumps(record,indent=2)+'\n')
archive=p/'ready_check_revision_raw.tar.gz';manifest=p/'ready_check_revision_raw_manifest.json';assert not archive.exists() and not manifest.exists()
files={}
for pattern in ['ready_wait*','wait_mode_encoding*']:
    for f in p.glob(pattern):
        if f.is_file():files[f.name]=f
        elif f.is_dir():
            for g in f.iterdir():assert g.is_file();files[str(g.relative_to(p))]=g
for n in ['ready_check_retraction.json','ready_wait_mode.cu','prepare_ready_wait_mode.py','run_ready_wait_mode.py','audit_ready_wait_mode.py',
          'prepare_ready_wait_unroll.py','run_ready_wait_unroll.py','audit_ready_wait_unroll.py','archive_ready_check_revision.py',
          'run_ablation.py','latency_microbench','latency_microbench.cu','latency_microbench.sass','latency_microbench_try0.fit.json',
          'ldred32.sass','controller_bound.py','ceiling_comparison.py','ceiling_comparison.json']:
    files[n]=p/n
hashes={n:sha(f.read_bytes()) for n,f in sorted(files.items())}
with tarfile.open(archive,'w:gz') as tf:
    for n,f in sorted(files.items()):tf.add(f,arcname=n,recursive=False)
with tarfile.open(archive,'r:gz') as tf:assert {e.name:sha(tf.extractfile(e).read()) for e in tf.getmembers()}==hashes
r=dict(archive=archive.name,bytes=archive.stat().st_size,sha256=sha(archive.read_bytes()),files=hashes,
       raw_entries_verified=True,parent=subprocess.check_output(['git','rev-parse','HEAD'],cwd=p,text=True).strip(),
       gpu_apps=subprocess.check_output(['nvidia-smi','--query-compute-apps=pid,process_name','--format=csv,noheader'],text=True).strip())
manifest.write_text(json.dumps(r,indent=2)+'\n');print('READY_CHECK_RAW_PRESERVED',len(files),r['bytes'],r['sha256'],flush=True)
