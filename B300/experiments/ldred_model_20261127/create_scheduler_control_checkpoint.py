"""Persist completed trace work and prepare a bounded source/audit commit."""
from pathlib import Path
import hashlib,json,tarfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
assert json.loads((p/'scheduler_control_local_verification.json').read_text())['status']=='PASS'
assert json.loads((p/'scheduler_control_summary.json').read_text())['launches']==6240
f=p/'CONTINUATION.md';old=f.read_text(encoding='utf-8');title='# Active goal checkpoint — 2026-11-28\n\n'
marker='## Authoritative latest: clock and NOP yield controls differ'
assert old.startswith(title) and marker not in old
intro='''## Authoritative latest: clock and NOP yield controls differ

This turn is PROGRESS, no blocker. Goal remains ACTIVE; actual FA maximum bottleneck/tightness unproved. Parent7099e262765ff93f2c1aab44aae3cb134f445920, branchb300-fa-ldred-model-20261127; follow-up commit scheduler_control_commit.json. No subagents/no foreign kill/no production change/no full-FA fit. Never stage T cutlass. Quarantined globaltimer+SourceCounters remain forbidden.

- New independent scheduler_clock_trace PTX/driver: oneCTA512threads179632shared,78regs0spill. Eachactivewarp32clock64 CS2R snapshots,eachfollowed9NOPs;320instructions,allstoresaftereachwarp'strace.13runtime masks includinglogical0/4/8/12samepartition and0/1differentpartition,twoorders;10warm10samples. HeaderSMID/warpid/mask/tid,all512threads/32snapshots/warp-laneuniformity/monotonicity andall20launchdigestschecked. ExplicitcubinloadingwithPTXJITdisabled,noPTXfallback,noNCU/noSourceCounters/no%globaltimer. Clockreadswriteregisters; notsourceRFreads. FirstsnapshottimedoesNOTestablishinitialeligibility. Trace-spanoverlapisnotreadywarpcount.
- Initial scaffold static auditexpected288instructions,butptxasinsertedoneNOP/group→320. RejectedBEFOREGPU,initialscript/hash/layoutrecordretained;re-auditedsamecubinusing--audit-existing,norecompile. All256NANOSLEEPfillersreplacedwithNOPbeforemeasurements;NANOSLEEPscaffoldNEVERrun. Fourfirstcontrolsclockstall1/4 x tailNOPraw1/0,eachonlyprescribedcontrolfields;104configs2080launches,exec42979TERMINAL. Singlewarpminimumspacings10/11/13/14supported,butextrafront-end/othergapsretained. Fourwarpforwardobservedspan/peaktraceoverlap:cs1tail1 1275/1;cs4tail1 1267/2;cs1tail0 1281/4;cs4tail0 1387/4. NotFAcyclesoruniversalhardwareparams.
- Prospective clock-stall4 holdout: only32bit109changeson32CS2Rstall4sites,reuse/markfield0,allotherbytesidentical. A/B/B/A4runs104configs2080launches,exec38820TERMINAL. Bothmaskorders,40retainedtraces/arm/fourwarpmask:baseline1267cycles/peakspanoverlap2,clockraw0 1364/3. Warp0aloneboth406total,two-samepartitionboth627;internalclocklocationscanchangeevenwhenwhole-spanidentical. Allfourwarpcanonicaltracevectorcrossarmmaxdeviation630,withinarm0. Raw0effectnotexplainedbyonlynext-cycleexclusion;cannotattributeonlytoFMAinputreusebecausebodyhasnoarithmeticinputreads. Actualpriority/front-end/writeallocationstillunknown.
- NOP-stall4 holdout: commonbasecs1tail1,thirdNOPofeachgroupstall4,thenonly32rawyieldbitsdiffer;allclockfieldsunchanged. A/B/B/A4runs104configs2080launches,exec53026TERMINAL. Fourwarp128? NO: observedspans1292raw1/1293raw0,peakspanoverlap4both;bothorders40traces/armrepeat. Warp0alone405both;othermasksretainfew-cyclewhole-spanor~10–12internalpointdifferences. NOPdidNOTreproduce97cycleclockeffect. IMPORTANT crossfamiliesalsochangedtargetposition/commonbaseline;doNOTclaimpureopcodecausalityorproveclock-onlyeffect,noracceptgenericprioritypolicyfromthesecharts.
- Independent full-outputauditfirst208configs/4160launches exec95084TERMINAL;expanded312configs/6240launches exec21439TERMINAL,allPASS. scheduler_trace_with_nop_result_audit.json preservesall3120postwarmtracespluschecks;allwarmrawalsoverified. check_clock_yield_redundancy.py96CPUcases comparecompletetimelinesforclock4/NOP4,1..4warps,2fallbacks,CSport1/2,3initialphases;allidenticalunderthehistoricalnext-cycle-onlyrulebecause4>=2. No nativeFAtimeread. scheduler_control_summary.json includesall52contrastsandlimits,notjustrepresentativetable.
- Rawarchive scheduler_control_raw.tar.gz389files13939140B SHA a6c1b51d636af6be979de657a8593a561901a8dfb0ecca785bff053b7416efba;archiverexec98804TERMINAL,SC P94939TERMINAL. A prematurelocalverifybeforeSCPfinishedfailedFileNotFound(noartifactmutation);afterobservingterminalranverificationoncecorrectly. All389rawentriesverifiedbeforecanonicalcopy,77smallfilesunpackedinto scheduler_control_raw_snapshot;312fulloutput.bin filesremaininsideverifiedrawarchive(avoidduplicating~869MB). LocalverificationPASS. Archivecontainsfullbins/source/cubin/SASS/logs/telemetry/dependencies. AllGPUidleatarchive;nojobsremainlive.
- Report SCHEDULER_CLOCK_CONTROLS.md;THEORETICAL_CEILING.mdtopupdated. Theorycode/numbersUNCHANGED803.3333333333,512/T63.7344%,nominal2.86805PF. LDRED0.54–1.40%andnative27reuse~.5%unchanged. DO NOT add97cyclesoruse1267/1364asFAtheory. No universalpolicyaccepted. Candidate historical dispatch_yield_candidate.py staysrejectedascomplete.
- NEXT meaningfulcontrolledtest: keepallclockfieldsfixed;atSAMEthird-NOPposition,replaceNOPwithnon-clockregister-producingoperation(e.g.deadregCS2R.SRZorconstantMOVafterlivenessaudit),compareyieldraw1/raw0atstall4. Thiscouldseparateclock/placementfromgeneralresult/dispatchcoupling. ExistingNOPcontrolalreadydone;donotrepeatunchangedcontrols. Needretainallotherfields,validateactualregisterliveness/output,andfreezehypothesesbeforedata. No suchvariantpreparedyet. DoNOTinferactualFApolicyfromclocktrace alone; nativeRFuniform/immediate/registermixstillimportant. Fullgoalnotcomplete.

---

'''
intro=intro.replace('Fourwarp128? NO: observedspans','Fourwarpobservedspans').replace('SC P94939','SCP94939')
f.write_text(title+intro+old[len(title):],encoding='utf-8',newline='\n')
names=['build_scheduler_clock_trace.py','prepare_scheduler_clock_trace.py','prepare_scheduler_clock_yield.py',
       'prepare_scheduler_nop_yield.py','run_scheduler_clock_trace.py','run_scheduler_clock_yield.py','run_scheduler_nop_yield.py',
       'scheduler_clock_trace_driver.cpp','scheduler_clock_trace.ptx','audit_scheduler_clock_trace.py',
       'check_clock_yield_redundancy.py','summarize_scheduler_control.py','archive_scheduler_control.py',
       'verify_scheduler_control_archive.py','create_scheduler_control_checkpoint.py','commit_scheduler_control.py',
       'scheduler_clock_layout_rejection.json','scheduler_clock_trace_scaffold_audit.json','scheduler_clock_trace_static_audit.json',
       'scheduler_clock_yield_static_audit.json','scheduler_nop_yield_static_audit.json','scheduler_yield_redundancy_check.json',
       'scheduler_clock_trace_runs.json','scheduler_clock_yield_runs.json','scheduler_nop_yield_runs.json',
       'scheduler_control_summary.json','scheduler_control_raw_manifest.json','scheduler_control_local_verification.json',
       'SCHEDULER_CLOCK_CONTROLS.md','THEORETICAL_CEILING.md','CONTINUATION.md']
names+=sorted(x.name for x in p.glob('scheduler_clock_trace_*.sass'))
changes=[]
for n in names:
    target=p/n;raw=target.read_bytes();canonical=('\n'.join(s.rstrip() for s in raw.decode('utf-8').splitlines()).rstrip()+'\n').encode('utf-8')
    if raw!=canonical:changes.append(dict(file=n,raw_sha256=sha(raw),canonical_sha256=sha(canonical)))
    target.write_bytes(canonical)
plan=dict(parent='7099e262765ff93f2c1aab44aae3cb134f445920',files={n:sha((p/n).read_bytes()) for n in names},
          normalizations=changes,raw_archive='scheduler_control_raw.tar.gz',raw_archive_sha256='a6c1b51d636af6be979de657a8593a561901a8dfb0ecca785bff053b7416efba',
          large_full_output_audit_and_logs='Retained in verified raw archive; not duplicated as Git text')
(p/'scheduler_control_commit_plan.json').write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8',newline='\n')
out=p/'scheduler_control_text_upload.tar.gz';assert not out.exists()
with tarfile.open(out,'w:gz') as tf:
    for n in names+['scheduler_control_commit_plan.json']:tf.add(p/n,arcname=n,recursive=False)
print('CHECKPOINT_PLAN',len(names),'files',len(changes),'normalizations','upload',out.stat().st_size)
