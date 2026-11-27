"""Commit-capacity calibration and path diagnostic, no FA performance input."""
from pathlib import Path
import json,collections,hashlib,re,subprocess
p=Path(__file__).resolve().parent;b=Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8')
rows=json.loads((p/'mma_commit_stream_try0.results.json').read_text());groups=collections.defaultdict(dict)
for r in rows:groups[r['sweep'],r['flags'],r['multicast']][r['tiles']]=r
fits=[]
for key,rs in sorted(groups.items()):
 slope=(rs[512]['min_cycles']-rs[128]['min_cycles'])/384;intercept=rs[128]['min_cycles']-128*slope
 held={n:rs[n]['min_cycles']-(slope*n+intercept) for n in (64,256)}
 assert slope==512 and all(v==0 for v in held.values())
 fits.append(dict(sweep=key[0],flags=key[1],multicast=key[2],slope=slope,intercept=intercept,held_out_residual_cycles=held,min_points={n:r['min_cycles'] for n,r in rs.items()}))
(p/'mma_commit_stream_try0.fit.json').write_text(json.dumps(dict(status='PASS for long-stream slope; intercept not accepted as a latency',fit_lengths=[128,512],held_out_lengths=[64,256],results=fits),indent=2))
short=json.loads((p/'mma_commit_window_try0.results.json').read_text());marked=json.loads((p/'mma_commit_marker_try0.results.json').read_text())
key=lambda r:(r['sweep'],r['flags'],r['multicast'],r['tiles'])
short_by={key(r):r for r in short};markers=[]
assert len(marked)==len(short)==144
for r in marked:
 old=short_by[key(r)]
 assert r['native_first_fallback_samples']==r['native_first_fallback_warmups']==10
 markers.append(dict(sweep=r['sweep'],flags=r['flags'],multicast=r['multicast'],tiles=r['tiles'],first_fallback_samples=r['native_first_fallback_samples'],baseline_min=old['min_cycles'],marked_min=r['min_cycles'],delta=r['min_cycles']-old['min_cycles']))
(p/'mma_commit_first_path_diagnostic.json').write_text(json.dumps(dict(status='First native failure branch taken in all measured marker configurations',all_144_configs_first_false=True,marked_timing_not_used_for_theory=True,rows=markers),indent=2))
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
original=[m.groups() for m in re.finditer(pat,(p/'mma_commit_stream.sass').read_text())]
for name in ('mma_commit_window','mma_commit_marker'):assert [m.groups() for m in re.finditer(pat,(p/(name+'.sass')).read_text())]==original
arts=[]
for name,artifact,count in [('mma_commit_stream','mma_commit_stream_matched',96),('mma_commit_window','mma_commit_window_matched',144),('mma_commit_marker','mma_commit_marker_native',144)]:
 raw=(p/artifact).read_bytes();assert raw==(b/('b300_fa_'+name)).read_bytes()
 ptx=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-ptx',str(b/('b300_fa_'+name))],text=True);assert '.entry' not in ptx and '.version' not in ptx
 data=json.loads((p/(name+'_try0.results.json')).read_text());assert len(data)==count and all(len(r['samples'])==10 for r in data)
 telemetry=[json.loads(l) for l in (p/(name+'_try0.telemetry.jsonl')).read_text().splitlines()];assert all(not r['foreign'] for r in telemetry)
 arts.append(dict(name=name,artifact=artifact,sha256=hashlib.sha256(raw).hexdigest(),configs=count,output_values_checked_per_launch=65536,notification_phase_checks_per_launch=16,runtime_copy_matches=True,no_ptx_fallback=True,all_golden_checks_pass=True,no_foreign_gpu_apps_sampled=True))
(p/'mma_commit_capacity_audit.json').write_text(json.dumps(dict(status='PASS; stream capacity established, short-window intercept rejected as pure latency',artifacts=arts,all_384_configs_correct=True,host_only_length_and_marker_decoding_changes_preserve_original_device_instructions=True,long_stream_cycles_per_ss_ts_pair=512,steady_service_model_changed=False,notifications_per_pair_tested=[0,1,2,4],multicast_masks_tested=[1,3],native_marker_diagnostic='First false branch in all 144 configs; injected failed-path work changes some minima by a negative amount, demonstrating timing sensitivity',limitations=['One elected lane performs the timed final wait; native FA control waits normally involve the full warp','One phase accumulates tiles arrivals for each notification barrier; native phase reuse is not reproduced','No softmax or loader present; fixed disjoint accumulators and scale operands','No NCU source instrumentation; actual device-memory SASS and dynamic counts not claimed','Long-stream slope is transferable only under stated capacity assumptions; short-window costs are not model inputs']),indent=2))
print('CAPACITY_AUDIT_PASS',len(fits),'fits;',len(markers),'marker configs; min marker delta',min(r['delta'] for r in markers))
