"""Check that the driver runs the patched native timestamp boundary."""
import csv,hashlib,json,re,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
prefix=OUT/f'ncu_handoff_boundary_try{next_attempt(OUT/"ncu_handoff_boundary")}'
cmd=[NCU,'--clock-control','none','--cache-control','none','--kernel-name-base','mangled',
     '--kernel-id','::regex:^_Z7handoff:1','--launch-count','1','--section','SourceCounters',
     '--export',str(prefix),str(BIN/'b300_fa_handoff_boundary')]
if not monitored_run(cmd,prefix,timeout=180):raise RuntimeError('Profile interrupted; inspect before retry')
source=prefix.with_suffix('.source.csv')
with source.open('w') as f:subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','source','--print-source','sass','--csv'],stdout=f,check=True)
loaded={}
for row in csv.reader(source.open()):
    if row and row[0].startswith('0x'):
        a=int(row[0],16);s=row[1].strip().rstrip(';')
        if a in loaded:assert loaded[a]==s
        loaded[a]=s
base=min(loaded);loaded={a-base:s for a,s in loaded.items()}
patch=json.loads((OUT/'handoff_boundary_patch_audit.json').read_text())
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
ins=[dict(pc=int(m[1],16),asm=m[2].strip(),hi=int(m[4],16)) for m in re.finditer(pat,(OUT/'barrier_handoff_boundary.sass').read_text())]
for x in ins:
    if int(patch['old_clock_pc'],16)<=x['pc']<=int(patch['arrive_pc'],16):
        assert ' '.join(x['asm'].replace('.reuse','').split())==' '.join(loaded[x['pc']].replace('.reuse','').split()),x
clocks=[j for j,x in enumerate(ins) if 'SR_CLOCKLO' in x['asm']];assert len(clocks)==5
consumer=clocks[0];exit_ins=ins[consumer-1]
assert 'BRA ' in exit_ins['asm'] and 'SYNCS.PHASECHK' in ins[consumer-2]['asm']
exit_stall=(exit_ins['hi']>>41)&15;assert exit_stall==5
start=next(x for x in ins if x['pc']==int(patch['new_clock_pc'],16));start_stall=(start['hi']>>41)&15;assert start_stall==1
rows=json.loads((OUT/'handoff_boundary_try0.summary.json').read_text())
selected=[r for r in rows if r['consumer_warps']==1 and r['delay_cycles'] in (128,512,2048)]
assert len(selected)==3 and all(r['handoff_min']==r['handoff_median']==r['handoff_p90']==44 and r['arrive_bracket_min']==2 for r in selected)
result=dict(loaded_boundary_matches=True,source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            patched_binary_sha256=hashlib.sha256((OUT/'barrier_handoff_boundary').read_bytes()).hexdigest(),
            start_to_arrive_encoded=start_stall,consumer_branch_to_clock_encoded=exit_stall,
            composite_clock_span=44,conditional_arrive_to_ready_branch_cycles=44-start_stall-exit_stall,
            validated_delay_cycles=[128,512,2048],consumer_warps_for_optimistic_parameter=1,
            profile_timing_used=False,limits=['Local CTA barrier, one arriving lane and one waiting warp',
                'Transfer to native multiple-arrival quorum is optimistic and conditional',
                'Same-SM CS2R timestamp offsets assumed equal; encoded exit delays applicable in idle probe',
                'Delay8192 hits a retry path; no universal extra61 cycles is added',
                'This is arrival-to-ready notification, not ready-check issue latency'])
assert result['patched_binary_sha256']==patch['patched_sha256']
(OUT/'handoff_boundary_model.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2),flush=True)
