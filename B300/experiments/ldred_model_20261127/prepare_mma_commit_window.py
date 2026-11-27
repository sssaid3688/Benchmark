"""Make notification operand preparation unconditional in the common binary.
Across runtime modes only the four UTCBAR predicates change execution.
No code motion, no scheduling-control changes, no loop/branch alterations.
"""
from pathlib import Path
import re,struct,subprocess,json,hashlib
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
raw=(p/'mma_commit_window').read_bytes();sass=(p/'mma_commit_window.sass').read_text()
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
xs=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,sass)]
assert all(x['pc']==j*16 for j,x in enumerate(xs))
clocks=[x for x in xs if 'SR_CLOCKLO' in x['asm']];assert [x['pc'] for x in clocks]==[0x3f00,0x47b0]
roi=[x for x in xs if 0x4340<=x['pc']<0x46f0]
assert len([x for x in roi if 'UTCQMMA' in x['asm']])==8
commits=[x for x in roi if 'UTCBAR' in x['asm']];assert len(commits)==4
assert [x['asm'].split()[0] for x in commits]==['@UP0','@UP1','@UP2','@UP2']
changes=[];ys=[]
for x in xs:
 y=dict(x)
 if 0x3f00<=x['pc']<0x47b0 and re.match(r'@UP[012] (LDCU|ULOP3\.LUT) ',x['asm']):
  y['lo']=(x['lo']&~(15<<12))|(7<<12)
  changes.append(dict(pc=hex(x['pc']),before=x['asm'],after=x['asm'].split(None,1)[1]))
 ys.append(y)
assert len(changes)==8
encode=lambda z:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in z)
needle=encode(xs);assert raw.count(needle)==1
new=raw.replace(needle,encode(ys));f=p/'mma_commit_window_matched';f.write_bytes(new);f.chmod(0o755)
out=subprocess.check_output([dump,'--dump-sass',str(f)],text=True);(p/'mma_commit_window_matched.sass').write_text(out)
z={int(m[1],16):m[2].strip() for m in re.finditer(pat,out)}
for change in changes:assert z[int(change['pc'],16)]==change['after'],change
for x in xs:
 if x['pc'] not in [int(c['pc'],16) for c in changes]:assert z[x['pc']]==x['asm']
ptx=subprocess.check_output([dump,'--dump-ptx',str(f)],text=True);assert '.entry' not in ptx and '.version' not in ptx
assert len([i for i,(a,b) in enumerate(zip(raw,new)) if a!=b])==8
p.joinpath('mma_commit_window_patch_audit.json').write_text(json.dumps(dict(status='STATIC PASS; runtime golden checks still required',original_sha256=hashlib.sha256(raw).hexdigest(),matched_sha256=hashlib.sha256(new).hexdigest(),changes=changes,all_control_words_unchanged=True,no_code_motion=True,no_ptx_fallback=True,per_iteration_ss_mma=4,per_iteration_ts_mma=4,per_iteration_commit_sites=[hex(x['pc']) for x in commits],loop_start='0x4340',loop_backedge='0x46e0',runtime_flags={'0':'no intermediate commits','1':'QK only','2':'PV only','3':'QK and PV','4':'two KV release commits','7':'all four'},limitations=['Accumulator addresses fixed and no softmax/loader; isolates stream capacity, not full FA','Whole bracket includes preparation, final wait and loop overhead; infer slope with held-out lengths','Intermediate barriers accumulate tiles arrivals in one phase; native per-tile reuse is not reproduced']),indent=2))
print('MMA_COMMIT_STREAM_STATIC_PASS')
