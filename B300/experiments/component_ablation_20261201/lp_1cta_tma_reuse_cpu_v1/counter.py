"""Ordinary work, actual-function and traffic capture; no clock or cache control."""
import argparse,csv,io,json,math,os,subprocess,sys
from pathlib import Path
from audit import H,P,sha,audit
from resident_gap import monitored
sys.path.insert(0,str(P))
from prepare_ordinary_counter_run import read_raw_csv
from prepare_recompiled_corr_policy import parse_sections,encode
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
OPS='sm__ops_path_tensor_op_utcqmma_src_fp8_dst_fp32_sparsity_off.sum';INST='sm__inst_executed_pipe_tensor.sum'
SF='l1tex__data_pipe_tc_wavefronts_mem_shared_op_utccp.sum';MA='l1tex__data_pipe_tc_wavefronts_mem_shared_op_utcmma_matrix_a.sum';MB='l1tex__data_pipe_tc_wavefronts_mem_shared_op_utcmma_matrix_b_scope_1cta.sum'
TMAI='sm__inst_executed_pipe_tma_pred_on_any.sum';TMAB='l1tex__m_xbar2l1tex_read_bytes_mem_global_op_tma_ld.sum'
METRICS=['gpu__time_duration.sum','sm__cycles_elapsed.avg',OPS,INST,'sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed',SF,MA,MB,TMAI,TMAB,
         'l1tex__tmain_requests.sum','lts__t_bytes.sum','lts__t_sector_hit_rate.pct','dram__bytes.sum']
p=argparse.ArgumentParser();p.add_argument('--run',action='store_true');p.add_argument('--audit-existing',action='store_true');p.add_argument('--ts',type=int,choices=[0,1],required=True);p.add_argument('--stages',type=int,choices=[1,2,4],required=True)
p.add_argument('--reuse',type=int,choices=[1,2],required=True);p.add_argument('--pool',type=int,choices=[1,8,64,256],required=True);p.add_argument('--tma',type=int,choices=[0,1],required=True);p.add_argument('--out-dir',type=Path,required=True);a=p.parse_args()
assert not (a.run and a.audit_existing)
if not (a.run or a.audit_existing):print(vars(a));raise SystemExit
audit();review=json.loads((H/'observation_review.json').read_text());obs_by={r['directory']:r for r in review['rows']}
for name in ('smoke_v1','matrix_v1'):
    r=json.loads((H/name/'result.json').read_text());assert r['status']=='PASS_TMA_SUPPLY_'+('SMOKE' if name.startswith('smoke') else 'MATRIX')
    assert r['binary_sha256']==sha(H/'tma_supply') and obs_by[name]['admitted']
if a.audit_existing:assert a.out_dir.exists() and not (a.out_dir/'result.json').exists()
else:
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
prefix=a.out_dir/'profile/capture';groups=1024;grid=148
cmd=[NCU,'--config-file','off','--clock-control','none','--cache-control','none','--profile-from-start','off','--replay-mode','kernel','--kernel-name-base','demangled',
     '--kernel-name','regex:.*tma_supply.*','--launch-count','1','--metrics',','.join(METRICS),'--export',str(prefix),str(H/'tma_supply'),str(a.ts),str(a.stages),str(grid),str(groups),str(a.pool),'0',str(a.tma),str(a.reuse),'1']
env=dict(os.environ)
for n in ('PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT'):env.pop(n,None)
if a.audit_existing:
    log=a.out_dir/'profile/run.log';assert json.loads(log.read_text().splitlines()[0].removeprefix('COMMAND '))==cmd
    status=json.loads((a.out_dir/'profile/status.json').read_text());assert status['status']=='RECORDED_SAMPLED_ACTIVITY';obs=status['assessment']
else:log,obs=monitored(cmd,a.out_dir/'profile',env,120,600)
rows=[json.loads(l) for l in log.read_text().splitlines() if l.startswith('{')];assert len(rows)==1 and rows[0]['output_exact'] and rows[0]['warmup']==10 and rows[0]['unique_sms']==grid
assert (rows[0]['ts'],rows[0]['stages'],rows[0]['pool'],rows[0]['tma'],rows[0]['reuse'])==(a.ts,a.stages,a.pool,a.tma,a.reuse)
rawcsv=a.out_dir/'capture.csv'
with rawcsv.open('w') as f:subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv','--print-units','base'],stdout=f,check=True)
v,u=read_raw_csv(rawcsv);n=lambda k:float(v[k].replace(',',''));assert all(k in v and math.isfinite(n(k)) for k in METRICS)
expected={OPS:2*128**3*groups*grid*a.reuse,INST:4*groups*grid*a.reuse,SF:8*groups*grid*a.reuse,MA:(0 if a.ts else 128*groups*grid*a.reuse),MB:128*groups*grid*a.reuse,
          TMAI:2*groups*grid*a.tma,
          'launch__grid_size':grid,'launch__block_size':512,'launch__shared_mem_per_block_static':0,'launch__shared_mem_per_block_dynamic':190464,'launch__shared_mem_per_block_driver':1024}
assert all(n(k)==x for k,x in expected.items()),{k:(n(k),x) for k,x in expected.items() if n(k)!=x}
logical_tma_bytes=(16384+512)*groups*grid*a.tma
assert n(TMAB)>=logical_tma_bytes and (a.tma or n(TMAB)==0)
funcs=parse_sections((H/'sass.txt').read_text());name=f'_Z10tma_supplyILb{a.ts}ELi{a.stages}EEv14CUtensorMap_stS0_PfPyPjS2_iiiii';words=encode(funcs[name]);rep=prefix.with_suffix('.ncu-rep');assert rep.read_bytes().count(words)==1
text=rawcsv.read_text();lines=text.splitlines();idx=next(i for i,l in enumerate(lines) if '"ID"' in l and '"Kernel Name"' in l)
names={r['Kernel Name'] for r in csv.DictReader(io.StringIO('\n'.join(lines[idx:]))) if r.get('ID','').isdigit()}
assert len(names)==1 and any(f'tma_supply<{value},{a.stages}>' in next(iter(names)).replace(' ','') for value in (str(a.ts),str(bool(a.ts)).lower()))
r=dict(status='PASS_TMA_SUPPLY_COUNTER',binary_sha256=sha(H/'tma_supply'),build_manifest_sha256=sha(H/'build_manifest.json'),driver_sha256=sha(__file__),monitor_sha256=sha(H/'resident_gap.py'),
       rows=rows,metrics=v,units=u,expected_work=expected,logical_tma_payload_bytes=logical_tma_bytes,raw_tma_read_bytes=n(TMAB),raw_equals_logical_tma_bytes=n(TMAB)==logical_tma_bytes,
       capture_driver_sha256=sha(H/'provenance/counter_initial.py') if a.audit_existing else sha(__file__),postprocessed_existing_capture=a.audit_existing,observation=obs,eligible=obs['labels']==['NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES'] and len(obs['configured_clock_power'])==1,
       log_sha256=sha(log),report_sha256=sha(rep),csv_sha256=sha(rawcsv),actual_function_bytes_match=True,actual_selected_kernel_names=sorted(names),function=name,function_sha256=__import__('hashlib').sha256(words).hexdigest(),
       role='Work/traffic/actual code identity only; use separately collected matrix clock64 intervals for performance. NCU covers initialization and output too.')
(a.out_dir/'result.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(dict(status=r['status'],ts=a.ts,stages=a.stages,pool=a.pool,tma=a.tma,replay_passes=v['profiler__replayer_passes'],eligible=r['eligible'])),flush=True)
