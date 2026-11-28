"""Single-byte source-register control for the failed gate smoke; no timing fit."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;nv='/usr/local/cuda-13.0/bin/';sha=lambda b:hashlib.sha256(b).hexdigest()
pattern=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pattern,s)]
encode=lambda xs:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
src=p/'ready_gate_g1_check_fallthrough';raw=src.read_bytes();xs=parse((p/(src.name+'.sass')).read_text())
uses=[x for x in xs if re.search(r'\bR12\b',x['asm'])]
assert len(uses)==2 and uses[0]['asm']=='LDC R12, c[0x0][0x39c]' and uses[1]['asm']=='SHF.L.U32 R2, R12, 0x1f, RZ'
check=next(x for x in xs if x['pc']==0x290)
assert check['asm']=='SYNCS.PHASECHK.TRANS64.TRYWAIT P0, [UR4+0x2bc20], R2'
assert (check['lo']>>32)&255==2
# Host launches always pass phase0: both R12 and the shifted R2 represent0.
source=(p/'ready_gate_probe.cu').read_text();assert 'n,mask,complete,0);' in source
code=encode(xs);assert raw.count(code)==1;at=raw.index(code)
ys=[dict(x) for x in xs];ys[xs.index(check)]['lo']=(check['lo']&~(255<<32))|(12<<32)
new=raw[:at]+encode(ys)+raw[at+len(code):]
diff=[i for i,(a,b) in enumerate(zip(raw,new)) if a!=b];assert diff==[at+0x290+4]
dest=p/'ready_phase_stable';assert not dest.exists();dest.write_bytes(new);dest.chmod(src.stat().st_mode)
dis=subprocess.check_output([nv+'cuobjdump','--dump-sass',str(dest)],text=True);(p/(dest.name+'.sass')).write_text(dis)
assert encode(parse(dis))==encode(ys)
assert parse(dis)[xs.index(check)]['asm']=='SYNCS.PHASECHK.TRANS64.TRYWAIT P0, [UR4+0x2bc20], R12'
resources=[subprocess.check_output([nv+'cuobjdump','--dump-resource-usage',str(f)],text=True) for f in [src,dest]]
assert resources[0]==resources[1]
assert '.entry' not in subprocess.check_output([nv+'cuobjdump','--dump-ptx',str(dest)],text=True)
plan=dict(status='STATIC PASS; one-variable phase-source control before launch',
          source=src.name,source_sha256=sha(raw),variant=dest.name,variant_sha256=sha(new),
          only_change='PHASECHK phase operand R2 -> R12; one byte; both values0 at issue for all host launches',
          unchanged='All other instructions/control bits, host code, resources, branch and consumer spacing',
          phase_source_uses=uses,phase_source_lifetime='R12 written once by phase kernel argument LDC and never overwritten',
          planned_launches=2,mode='smoke: incomplete and completed barrier',
          prespecified_interpretation='If incomplete smoke still fails, this isolated phase-source change is insufficient; do not infer a new latency. If it passes, investigate phase operand lifetime separately before measuring.',
          full_FA_timing_used=False,candidate_accepted_for_FA=False)
(p/'ready_phase_plan.json').write_text(json.dumps(plan,indent=2)+'\n')
print('READY_PHASE_STATIC_PASS',diff,flush=True)
