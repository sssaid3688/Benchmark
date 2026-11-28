"""Prepare an explicit owned-text checkpoint after verified raw preservation."""
from pathlib import Path
import hashlib, json, tarfile
p = Path(__file__).resolve().parent
sha = lambda b: hashlib.sha256(b).hexdigest()
v = json.loads((p/'scheduler_writer_local_verification.json').read_text())
assert v['status'] == 'PASS' and v['raw_members_verified'] == 285
a = json.loads((p/'scheduler_writer_summary.json').read_text())
assert a['ordinary_launches'] == 4680 and a['new_FA_parameters'] == []
f = p/'CONTINUATION.md'
old = f.read_text(encoding='utf-8')
title = '# Active goal checkpoint — 2026-11-28\n\n'
marker = '## Authoritative latest: same-PC writer controls do not reproduce clock effect'
assert old.startswith(title) and marker not in old
intro = '''## Authoritative latest: same-PC writer controls do not reproduce clock effect

This turn is PROGRESS, no external blocker. Goal ACTIVE; actual full FA bottleneck/tightness still unproved. Parent 5c967cd82be9898f3a154d14f5ddab0a13d3ce37; follow-up commit recorded in scheduler_writer_commit.json. No subagents/foreign kill/production FA change/full-FA fitting. Never stage unrelated T cutlass. Quarantined globaltimer+SourceCounters remain forbidden.

- Finite same-PC writer control COMPLETE. Base cs1_nop4_y1; 32 target NOPs at 0x130+i*0xa0 replaced with CS2R.32 R71,SRZ (constant0) or IMAD.MOV.U32 R71,RZ,RZ,1 (constant1). All clock instructions/fields/PCs and target stall4 identical. Each raw1/raw0 pair differs ONLY 32 bit109s/32 bytes, all other code/resources identical; explicit cubin/no PTX JIT. Static disassembly equals complete intended word array. R71 address/mask uses at10/a0/b0 precede trace; only later use original tag store1550. Result observed in existing output tag; no additional timed store. Host checker updated only; kernel not recompiled. Two unchanged-NOP+writer-marker negative checks return5 TAG_MISMATCH as predicted.
- One NOP reference + CS2R A/B/B/A + MOV A/B/B/A =9 positive processes,234 configs,4680 ordinary launches; plus2 expected-failed negative launches. Each config10warm10samples,13masks,twoorders. GPU controller session90512 TERMINAL0, final SCHEDULER_WRITER_ALL_DONE_WITH_NEGATIVES. Never rerun it. No foreign work in sampled telemetry.
- CPU audit first SSH session99844 lost connection; later syntax-only remote inspection failed due PowerShell quoting (no measurement). Correct here-string inspection confirmed no surviving auditor and no audit JSON. Then launched CPU-only audit PID1396290 with persistent log; it completed, no live PID. All4680 full output blocks/FNVs and headers/markers/lane equality/monotonicity/mod4 groups checked PASS. Retain2340 whole postwarm traces, no synthetic minima. Independent log + launch record archived. No GPU rerun or profiler.
- Both sweep orders/fourwarp0,4,8,12: CS2R.SRZ raw1/raw0 both1269cycles,peakspanoverlap2; MOV1292/1293,peak4. Singlewarp0 both405; pair0/4 CS2R629both,MOV628both. Other mask/order span differences0..7 retained; some singlewarp2..5cycle changes and interior clock variations remain. All52contrasts saved. Neither writer reproduces old97cycle clock-yield gap. General result-producing instruction overhead unsupported. NOT proof SR_CLOCK-only cause: old clock family also differs commonfields/targetposition. Trace overlap is not eligiblewarp count, firsttimestamps not initial-readiness evidence. No new universal scheduler policy or FA constant accepted.
- Archive scheduler_writer_raw.tar.gz285files9698161B SHA f2ba1c749cdd09b145d57f90c27751a593f2f5866f9ec0f18ca465625b660a08, remote verified. Archiver40642TERMINAL, SCP11199TERMINAL before local verify. All285 local entries verified;49small files unpacked to scheduler_writer_raw_snapshot;234valid+2emptynegative outputbins retained in rawarchive(~652MB uncompressed). scheduler_writer_local_verification.json PASS. Raw hashes precede canonical SASS normalization.
- Report SCHEDULER_WRITER_CONTROLS.md. THEORETICAL_CEILING.md rewritten as current concise accepted model+ablation table, no numerical code/model changes. Exact old report saved THEORETICAL_CEILING_HISTORY_20261128.md SHA926129779e70d0529fb788803a8a163bf40ebe48286c85fc1e4c32b21029c950; refresh script and provenance JSON retained. ceiling_comparison.json remains SHA9d455fdd3643d35f70d0865342df1f0853089288096c8c9cbea41cb3c2f7755b. Conditional bound803.333,512/T63.7344%,nominal2.86805PF,2032MHz3.14036PF,baseclock comparison62.63..62.85% unchanged. LD.RED0.54..1.40% complete, native27reuse~.5% unchanged.
- NEXT: Do not repeat completed clock/NOP/writer controls or add97cycles toFA. Actual full bottleneck remains unknown. Prefer native operand-combination resource constraints or independently closed multiwarp/cross-CTA handoff latency; a new arbitration candidate must predict held-out independent traces before native application. Firstsnapshotcoldfetch/readiness and execution-port eligibility remain unresolved. Do not choose a policy by closeness to FA, do not present relaxed803.333 as hardware optimum. Current selected resource-window closure already fixed; rerunning same operator cannot add evidence. No experiment remains live.

---

'''
f.write_text(title+intro+old[len(title):],encoding='utf-8',newline='\n')
names = ['prepare_scheduler_writer_control.py','run_scheduler_writer_control.py','audit_scheduler_writer_control.py',
         'archive_scheduler_writer_control.py','verify_scheduler_writer_archive.py','scheduler_writer_trace_driver.cpp',
         'scheduler_writer_static_audit.json','scheduler_writer_runs.json','scheduler_writer_negative_audit.json',
         'scheduler_writer_audit_launch.json','scheduler_writer_summary.json','scheduler_writer_raw_manifest.json',
         'scheduler_writer_local_verification.json','SCHEDULER_WRITER_CONTROLS.md','THEORETICAL_CEILING.md',
         'THEORETICAL_CEILING_HISTORY_20261128.md','refresh_theoretical_ceiling_report.py','theoretical_report_refresh.json',
         'CONTINUATION.md','create_scheduler_writer_checkpoint.py','commit_scheduler_writer_control.py']
names += sorted(x.name for x in p.glob('scheduler_clock_trace_cs1_writer_*.sass'))
assert len(names)==25
normalizations=[]
for n in names:
    target=p/n
    raw=target.read_bytes()
    canonical=('\n'.join(s.rstrip() for s in raw.decode('utf-8').splitlines()).rstrip()+'\n').encode('utf-8')
    if raw!=canonical:
        # The historical report must remain an exact-byte snapshot.
        assert n!='THEORETICAL_CEILING_HISTORY_20261128.md'
        normalizations.append(dict(file=n,raw_sha256=sha(raw),canonical_sha256=sha(canonical)))
    target.write_bytes(canonical)
plan=dict(parent='5c967cd82be9898f3a154d14f5ddab0a13d3ce37',files={n:sha((p/n).read_bytes()) for n in names},
          normalizations=normalizations,raw_archive='scheduler_writer_raw.tar.gz',raw_archive_sha256=v['archive_sha256'],
          full_output_audit_and_logs='Retained in verified raw archive; large JSON and binary outputs not duplicated as Git text')
(p/'scheduler_writer_commit_plan.json').write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8',newline='\n')
out=p/'scheduler_writer_text_upload.tar.gz'
assert not out.exists()
with tarfile.open(out,'w:gz') as tf:
    for n in names+['scheduler_writer_commit_plan.json']:
        tf.add(p/n,arcname=n,recursive=False)
print('CHECKPOINT_PLAN',len(names),'FILES',len(normalizations),'NORMALIZATIONS',out.stat().st_size,'BYTES')
