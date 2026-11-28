"""Commit-ready current-state checkpoint after both raw archives are verified."""
from pathlib import Path
import ast,hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
for stem,count in [('mma_grid_scale',92),('mma_grid_load',38)]:
    a=json.loads((p/(stem+'_local_verification.json')).read_text());assert a['status']=='PASS' and a['raw_members_verified']==count
assert json.loads((p/'mma_grid_scale_model_integration.json').read_text())['all_prior_model_and_comparison_values_unchanged']
f=p/'CONTINUATION.md';old=f.read_text(encoding='utf-8');title='# Active goal checkpoint — 2026-11-28\n\n'
marker='## Authoritative latest: full-device tensor capacity validated; sustained range bounded'
assert old.startswith(title) and marker not in old
intro='''## Authoritative latest: full-device tensor capacity validated; sustained range bounded

This turn is PROGRESS. Goal ACTIVE, complete FA bottleneck/tightness unproved. Parent ed99c85d1821aa2b965f3ef017209e79348b172a; follow-up commit mma_grid_commit.json. No subagents, foreign kills, production FA changes or full-FA fitting. Preserve T cutlass. Quarantined globaltimer+SourceCounters remains forbidden.

- Revalidated current HEAD and idle GPU. Existing MMA/copy service probes used one2SMcluster only; no previous whole-grid transfer test found. New mma_grid_scale supports1/8/37/74clusters with runtime-only grid change in one SASS-only sm103a binary. Cooperative grid barrier before EACH timed window ensures coexistence;148distinctSMIDs checked every full-device launch, not just occupancy prediction. 512threads/CTA,49regs0stack/local,CUDAreportedstatic24588+dynamic155044=179632B;cuobjdumpreportsstatic25612(+1024),differencepreservedwithoutphysicalexplanation;allgridsidenticalallocations. Same-SM clock64 subtraction only, no cross-SM epoch comparisons. All8SS/TS MMA present between clocks4220/4750,1624 totalinstructions;4 explicit tcgen05 sync fence pairs, grid barriers outside timing, no local memory/calls in timed region. PTX audit separate, no runtime fallback;CUDA_DISABLE_PTX_JIT1.
- Prespecified lengths64/256 training,128/512 holdout;32rounds,10warm10sample launches, both grid/length orders. Smoke2launches session15110TERMINAL;full640launches/32configs session5666TERMINAL. Every launch full65536float/cluster golden checked, digest recomputed independently;all timestamp/SMID/header records verified. Audit83010TERMINAL,307200postwarm full windows retained including firstinternalround. Everyraw warm outputrecordalso audited. Predicted512service slopes:1/8/37clusters511.9947916667bothorders,74clusters512exactbothorders. Full-grid medianT(n)=512n+337. Allholdoutwindows residual<=50cycles, frozen256tolerancepassed;allslopeswithinprospective1%. Neither337norobservedwindowcyclesaddedperKVtoFA. Mean slopes and everyhistogram retained. No newFAparameter.
- First short telemetry peaked232.12W,so added sustained test. Failedprototype mma_grid_stress host-only4096rounds hadidentical1624devicewords but FIRSTlaunch1cluster/tiles512 failedgolden:i0 got67108864 expected268435456;exit6,session25105TERMINAL. DO NOT rerun as timingdata;no timing inference,onlyonefailedlaunch. Exact internal accumulation precision/order NOTestablished;doNOT diagnoseFAprecisionfromthis. Failedsources/binary/log/telemetry/emptytracearchived. No GPU fault/foreignjob.
- Valid mma_grid_sustained uses512rounds/tiles512,clusters1/74forwardreverse;host enqueues20independentkernelsbeforeanyreadback,disjointoutput/timestamp/meta buffers,eachkernelclearsaccumulators. Still10warm+10measured,not10batches. Finalexpected33554432,alloutputsfullychecked. Entire1624devicewordarray/controlbits IDENTICAL toshortbinary;onlyhostconfig/duration/enqueuepolicychanged. FirstcompileSSH63761timedoutBEFOREremoteartifacts/processesexisted;verifiedabsence,actualcompile66549TERMINALstaticPASS. GPU34111TERMINAL80launches;CPUauditTERMINAL768000retainedwindows. Fullgridmedian262480vsprior262481prediction,allwindowerrorsmax12;singleclustermedian262479,maxerror9. Telemetry26samples,SM2032MHz,max634.9W,utilmax100%,none>900W. Thus sustained scopevalidated,NOT1100WpowercaporNCUbaseclockregime. FullFAsoftmax/TMA/operandmixabsent. Totalaccepted722launchesincl2smoke,oneinvalidprototype;formalretained1075200windows.
- Short raw mma_grid_scale_raw.tar.gz92files5789736B SHA f90c5d5489225426c900db0bea87106add0e494e3bae271ec9665186cfbb09aa;archiver27566TERMINAL,SCP60740TERMINALbeforeverify. All92localverified;24smallunpacked,68outputbinsretainedarchive. Long/failed raw mma_grid_load_raw.tar.gz38files12525877B SHA f17c7c31984493a60c6c17cb17701c491a8ba186192b185985268f7d28304052;archiverTERMINAL,SCP87967TERMINALbeforeverify;38localverified,29smallunpacked,9outputbinsinarchive. RawhashesprecedeSASSnormalization. No jobsremainlive.
- Report TENSOR_FULL_DEVICE_CAPACITY.md, mainTHEORETICAL_CEILING.md updated. ceiling_comparison.py validatesindependentgridandsustainedsummary BEFOREreadingFAobservations;addsONLYfull_device_TC_capacity_validationmetadata. Alloldmodel/comparisonvaluesbyte-equivalentafterremovingnewobject. IntegrationauditJSONPASS:oldJSONSHA9d455fdd3643d35f70d0865342df1f0853089288096c8c9cbea41cb3c2f7755b,newrawJSONecb8213bac562b5423f9fc7426bb8158dd266e0b4c3ebfa436b2cb92c233f7dc,canonicalhashincommitplan. Conditional803.333,512/T63.7344%,nominal2.86805PF,2032MHz3.14036PF,basecomparison62.63..62.85%allunchanged. LDRED0.54..1.40%unchanged.
- NEXT: Do not repeat finished grid sweeps or failed4096accumulation. Full-device512transfer is supported at2032MHzandobserved<=635W,notallpower/clockregimes. A finite ordinaryNCUbase-clock independentcapacitycheck could close same-clock transfer before usingbase-clockFA comparison;mustusehardwaremetricsonly,noSourceCounters/no%globaltimer,loadedcodeauditifprofilerJITchanges. Or focus actualnative uniform/immediate/register operandmix orcompletecross-CTAclosedloop,as oldgreedy/yieldmodelsstillrejected. Biggest actualFAconstraint remains unproved. No goalcompletionclaim.

---

'''
f.write_text(title+intro+old[len(title):],encoding='utf-8',newline='\n')
names=['mma_grid_scale.cu','prepare_mma_grid_scale.py','run_mma_grid_scale.py','audit_mma_grid_scale.py',
       'archive_mma_grid_scale.py','verify_mma_grid_scale_archive.py','mma_grid_scale.sass','mma_grid_scale.audit.ptx',
       'mma_grid_scale_plan.json','mma_grid_scale_static_audit.json','mma_grid_scale_resources.txt',
       'mma_grid_scale_smoke_runs.json','mma_grid_scale_full_runs.json','mma_grid_scale_summary.json',
       'mma_grid_scale_raw_manifest.json','mma_grid_scale_local_verification.json',
       'prepare_mma_grid_stress.py','run_mma_grid_stress.py','mma_grid_stress.cu','mma_grid_stress.sass',
       'mma_grid_stress_plan.json','mma_grid_stress_static_audit.json',
       'prepare_mma_grid_sustained.py','run_mma_grid_sustained.py','audit_mma_grid_sustained.py',
       'mma_grid_sustained.cu','mma_grid_sustained.sass','mma_grid_sustained_plan.json',
       'mma_grid_sustained_static_audit.json','mma_grid_sustained_runs.json','mma_grid_sustained_summary.json',
       'archive_mma_grid_load.py','verify_mma_grid_load_archive.py','mma_grid_load_raw_manifest.json','mma_grid_load_local_verification.json',
       'ceiling_comparison.py','ceiling_comparison.json','mma_grid_scale_model_integration.json',
       'TENSOR_FULL_DEVICE_CAPACITY.md','THEORETICAL_CEILING.md','CONTINUATION.md','create_mma_grid_checkpoint.py','commit_mma_grid.py']
norm=[]
for n in names:
    f=p/n;raw=f.read_bytes();canonical=('\n'.join(s.rstrip() for s in raw.decode('utf-8').splitlines()).rstrip()+'\n').encode('utf-8')
    if raw!=canonical:norm.append(dict(file=n,raw_sha256=sha(raw),canonical_sha256=sha(canonical)))
    f.write_bytes(canonical)
    if n.endswith('.py'):ast.parse(f.read_text(encoding='utf-8'),filename=n)
plan=dict(parent='ed99c85d1821aa2b965f3ef017209e79348b172a',files={n:sha((p/n).read_bytes()) for n in names},normalizations=norm,
          raw_archives=['mma_grid_scale_raw.tar.gz','mma_grid_load_raw.tar.gz'],large_outputs='Preserved in verified raw archives; no duplicated large Git text arrays')
(p/'mma_grid_commit_plan.json').write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8',newline='\n')
out=p/'mma_grid_text_upload.tar.gz';assert not out.exists()
with tarfile.open(out,'w:gz') as tf:
    for n in names+['mma_grid_commit_plan.json']:tf.add(p/n,arcname=n,recursive=False)
print('MMA_GRID_CHECKPOINT',len(names),'FILES',len(norm),'NORMALIZATIONS',out.stat().st_size,'BYTES')
