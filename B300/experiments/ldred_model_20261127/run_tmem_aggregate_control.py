"""Match native score-pair completion tracking: only the last load sets a barrier."""
import hashlib,json,re,struct,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
patch=json.loads((OUT/'tmem_boundary_patch_audit.json').read_text())
src=OUT/'tmem_boundary_wait.cubin';raw=src.read_bytes();assert hashlib.sha256(raw).hexdigest()==patch['wait_cubin_sha256']
part=next(s for s in (OUT/'tmem_boundary_wait.sass').read_text().split('Function : ')[1:] if 'ILi4EE' in s.splitlines()[0])
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
ins=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,part)]
loads=[x for x in ins if x['asm'].startswith('LDTM')];assert len(loads)==2
first,last=loads;first_bar=(first['hi']>>46)&7;last_bar=(last['hi']>>46)&7
assert first_bar<6 and last_bar<6 and first_bar!=last_bar
stop=next(x for x in ins if x['pc']==int(next(r for r in patch['changed_functions'] if r['mode']==4)['end_clock_pc'],16))
def encode(seq):return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in seq)
needle=encode(ins);assert raw.count(needle)==1
at=raw.index(needle);first['hi']=(first['hi']&~(7<<46))|(7<<46)
stop['hi']=(stop['hi']&~(63<<52))|((1<<last_bar)<<52)
new=raw[:at]+encode(ins)+raw[at+len(needle):]
changes=[i for i,(a,b) in enumerate(zip(raw,new)) if a!=b]
allowed={at+first['pc']+8+i for i in range(8)}|{at+stop['pc']+8+i for i in range(8)}
assert set(changes)<=allowed and len(new)==len(raw)
dest=OUT/'tmem_boundary_aggregate.cubin';dest.write_bytes(new)
with (OUT/'tmem_boundary_aggregate.sass').open('w') as f:subprocess.run(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-sass',str(dest)],stdout=f,check=True)
audit=dict(base_sha256=hashlib.sha256(raw).hexdigest(),aggregate_sha256=hashlib.sha256(new).hexdigest(),
           mode_changed=4,first_load_write_barrier_before=first_bar,first_load_write_barrier_after=7,
           last_load_write_barrier=last_bar,stop_wait_mask=1<<last_bar,changed_byte_offsets=changes,
           other_instruction_bits_unchanged=True,interpretation='One factor: separate vs aggregated load completion bookkeeping. Matches native first-load no-write-barrier form; register/barrier IDs and neighboring address instructions still differ.')
(OUT/'tmem_aggregate_patch_audit.json').write_text(json.dumps(audit,indent=2))
prefix=OUT/f'tmem_boundary_aggregate_try{next_attempt(OUT/"tmem_boundary_aggregate")}'
if not monitored_run([str(BIN/'b300_fa_tmem_boundary'),str(dest)],prefix,timeout=180):raise RuntimeError('Invalid aggregate control')
rows=[json.loads(x) for x in prefix.with_suffix('.log').read_text().splitlines() if x.startswith('{')];assert len(rows)==18
summary=[{k:v for k,v in r.items() if not k.endswith('_raw')} for r in rows]
prefix.with_suffix('.summary.json').write_text(json.dumps(summary,indent=2))
print(json.dumps([r for r in summary if r['mode']==4],indent=2),flush=True)
