"""Create a concise durable continuation and explicit owned-text commit plan."""
from pathlib import Path
import hashlib,json
p=Path(__file__).resolve().parent
result=json.loads((p/'native_reuse_result_audit.json').read_text());assert result['status']=='PASS'
assert json.loads((p/'ceiling_comparison.json').read_text())['model']['conditional_combined_bound_cycles']==803.3333333333334
f=p/'CONTINUATION.md';old=f.read_text(encoding='utf-8');marker='## Authoritative latest: native reuse transfer remains small'
assert marker not in old
intro='''## Authoritative latest: native reuse transfer remains small

This supersedes all older live-job notes. This turn is PROGRESS, no blocker; complete actual FA bottleneck/tightness remains unproved, goal ACTIVE. Parent 5a9daf3296b4f9fb6c0478890ea6a3110d3716f7, branch b300-fa-ldred-model-20261127; this follow-up commit in native_reuse_commit.json. No subagents, no foreign jobs stopped, no production FA change, no full-FA time fitted to theory. Never stage unrelated T cutlass. Quarantined globaltimer+SourceCounters remains forbidden.

- Rechecked archived valid native per-PC CSV SHA eee3cade789d2dd9aadd9fd10d77938377f00072d50b44f088498b8c5d9b72e0. audit_native_wait_samples.py/json: exported long_sb1469744, not-issued813125. corr7c90 stats wait672817, softmax9b90 QK wait296287, together65.9369%; epilogue132c0 final wait199321. Counts are diagnostics, NOT latency or bottleneck ranking; do not mix exported vs whole-kernel denominators. Prior INDEPENDENT_CALIBRATION_RESULTS already identified these waits; this is provenance-checked quantification, not a new hardware constant.
- Native controlled reuse diagnostic prepared/run/audited. Baseline executable SHA c7d7ece104b2cb8d755bcaa6c5c3e6472d2447df6fb816374c9b705b9facddb7. Only ResidualMask steady softmax9b00..ae80: clear27bits in27FFMA2s,25C-sourceR85 with B=UR7,2B-sourceR85 with immediateC. Allraw1, no special scheduling marks. Entire executable differs27bytesonly; arithmetic, control intervals/yield/scoreboards, metadata, otherfunctions, embeddedPTX unchanged. Native operand mix differs substantially from old isolated two-scalar-source FMA probe. Not a global reuse-off or yield ablation.
- Golden S129/8193/8193 x2arms=6processes allO/LSE pass andpairdigestsidentical. Performance H16S170100 only, NSYS andordinaryNCU each original/off/off/original,10warm10sample/process. Eightvalidperfprocesses80retainedkernel times; all8longshapeO/LSEdigestsidentical, longgoldenNOTperformed. Sampledtelemetrynoforeign. Default NSYS bestoriginal136.042659ms/off136.761430ms (+.528342%);median136.4219225/137.0558475 (+.464680%). NCUbase best226.218784/227.360704 (+.504786%),median226.557904/227.872256 (+.580140%). MHzoriginal1079.941655..1083.128956/off1079.022947..1083.273453;bestelapsedcycle ratio+ .523028%,diagnosticONLY. Allsamples in native_reuse_result_audit.json.
- Initial NCU baseline withCUDA_DISABLE_PTX_JIT=1 failedkernelpreparation beforeanyreport; controller exec92685TERMINALexit1, GPUidle. Failedlog/telemetrykept. continue_native_reuse_ncu.py onlyunsetsflagforbotharms,doesNOTrerungolden/NSYS, finite4NCUruns exec46439TERMINAL0. CauseconsistentwithJITdisabledprofilerconflict,notinternallyproved. AllfourreportELFmodules containexactexpected4936instruction/78976byte nativefunctionincludingcontrolbits,andNOTotherarm. Thus actualmodifiedmoduleverifieddespiteallowingprofilerJIT. SourceCSVstrips.reuse,doNOTusemnemoniconlyascontrolbitaudit. No SourceCounters; eachsampleonepass.
- Audit initiallycountedwarningasProfilingline,thenexpectedcycle/sinsteadactualhz; parserfixed,re-readexistingreports,noGPUreruns. LocalrawverifyfirststoppedonCRLF-vs-LF JSON difference for waitdiagnostic; fixedtoverifyall71rawentries andpreserveJSON-equivalentcanonicalfilewithbothhashes. No rawdataoverwritten.
- Raw archive native_reuse_control_raw.tar.gz 71files14346554bytes SHA fee4f14ca068f6c772b9462674d232500147b844ae013d64a917663569c46f5e. Archiveexec47607TERMINAL;SCP92920TERMINAL; all71entriesverifiedlocallybeforecanonicalnormalization. Rawfilesin native_reuse_raw_snapshot; archiveincludes2executables,fullSASS,4NCUreports/sourceexports,4NSYStraces,failedlog,allvalidlogs/telemetry anddependencies. native_reuse_local_verification.json PASS. Report NATIVE_REUSE_TRANSFER.md. No live work remains.
- Theory code/numerics unchanged:803.3333333333,512/T=.63734439834,nominal2.86804979253PF,2032MHz3.14036068318PF. LDREDablationunchanged0.54–1.40%. Existing27FFMA2reusehints haveonly~.5%nativeeffect; old~80cycleisolatedyield/reuselossMUSTNOTbeaddedtoFA. DoesNOTdisproveotherRF/read/dispatchcontention. Nextindependentreadmodelmustuseactualnativeuniform/immediate/registermix,notblindlycontinueoldtwoscalar-sourceFMAprobe. Completebottleneck/tightnessstillunproved; donotmarkgoalcomplete.

---

'''
title='# Active goal checkpoint — 2026-11-28\n\n'
assert old.startswith(title)
f.write_text(title+intro+old[len(title):],encoding='utf-8',newline='\n')
files=['prepare_native_reuse_control.py','run_native_reuse_control.py','continue_native_reuse_ncu.py',
       'audit_native_reuse_control.py','audit_native_wait_samples.py','archive_native_reuse_control.py',
       'verify_native_reuse_archive.py','create_native_reuse_checkpoint.py','commit_native_reuse_control.py',
       'native_reuse_static_audit.json','native_reuse_runs.json','native_reuse_result_audit.json',
       'native_reuse_ncu_recovery.json','native_reuse_control_raw_manifest.json','native_reuse_local_verification.json',
       'native_wait_samples_audit.json','NATIVE_REUSE_TRANSFER.md','THEORETICAL_CEILING.md','CONTINUATION.md']
# Logs remain in the verified raw archive; respect the repository's log ignore rule.
sha=lambda b:hashlib.sha256(b).hexdigest();normalizations=[]
for name in files:
    target=p/name;raw=target.read_bytes();txt=raw.decode('utf-8');canon=('\n'.join(line.rstrip() for line in txt.splitlines())+'\n').encode('utf-8')
    if raw!=canon:normalizations.append(dict(file=name,before_sha256=sha(raw),after_sha256=sha(canon)))
    target.write_bytes(canon)
plan=dict(parent='5a9daf3296b4f9fb6c0478890ea6a3110d3716f7',
          files={n:sha((p/n).read_bytes()) for n in files},normalizations=normalizations,
          raw_archive='native_reuse_control_raw.tar.gz',raw_archive_sha256='fee4f14ca068f6c772b9462674d232500147b844ae013d64a917663569c46f5e')
(p/'native_reuse_commit_plan.json').write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8',newline='\n')
print('CHECKPOINT_AND_EXPLICIT_PLAN',len(files),'files',len(normalizations),'normalizations')
