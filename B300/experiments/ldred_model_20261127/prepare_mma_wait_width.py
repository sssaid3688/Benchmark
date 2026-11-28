"""Audit runtime wait-mask comparison; make commit operand setup common.

Both wait widths execute one native kernel image. This probe intentionally
changes active participation at the final wait only; it is a stream probe,
not a copy of the native FA closed feedback loop.
"""
from pathlib import Path
import re, struct, subprocess, json, hashlib

p = Path(__file__).resolve().parent
dump = '/usr/local/cuda-13.0/bin/cuobjdump'
raw = (p / 'mma_wait_width').read_bytes()
sass = (p / 'mma_wait_width.sass').read_text()
pat = r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
xs = [dict(pc=int(m[1], 16), asm=m[2].strip(), lo=int(m[3], 16), hi=int(m[4], 16))
      for m in re.finditer(pat, sass)]
assert all(x['pc'] == j * 16 for j, x in enumerate(xs))
at = {x['pc']: x for x in xs}
assert [x['pc'] for x in xs if 'SR_CLOCKLO' in x['asm']] == [0x3ee0, 0x48d0]
assert at[0x47e0]['asm'] == 'BSYNC.RECONVERGENT B1'
assert at[0x4880]['asm'] == 'VOTE.ANY R17, PT, PT'
assert at[0x48a0]['asm'].startswith('SYNCS.PHASECHK.TRANS64.TRYWAIT')
assert at[0x48b0]['asm'] == '@!P1 BRA 0x6700'
roi = [x for x in xs if 0x43b0 <= x['pc'] < 0x4760]
assert len([x for x in roi if 'UTCQMMA' in x['asm']]) == 8
commits = [x for x in roi if 'UTCBAR' in x['asm']]
assert [x['asm'].split()[0] for x in commits] == ['@UP0', '@UP1', '@UP2', '@UP2']
changes, ys = [], []
for x in xs:
    y = dict(x)
    if 0x3ee0 <= x['pc'] < 0x48d0 and re.match(r'@UP[012] (LDCU|ULOP3\.LUT) ', x['asm']):
        y['lo'] = (x['lo'] & ~(15 << 12)) | (7 << 12)
        changes.append(dict(pc=hex(x['pc']), before=x['asm'], after=x['asm'].split(None, 1)[1]))
    ys.append(y)
assert len(changes) == 8
encode = lambda z: b''.join(struct.pack('<QQ', x['lo'], x['hi']) for x in z)
needle = encode(xs)
assert raw.count(needle) == 1
new = raw.replace(needle, encode(ys))
f = p / 'mma_wait_width_matched'
f.write_bytes(new)
f.chmod(0o755)
out = subprocess.check_output([dump, '--dump-sass', str(f)], text=True)
(p / 'mma_wait_width_matched.sass').write_text(out)
z = {int(m[1], 16): m[2].strip() for m in re.finditer(pat, out)}
modified = {int(c['pc'], 16): c['after'] for c in changes}
for x in xs:
    assert z[x['pc']] == modified.get(x['pc'], x['asm'])
ptx = subprocess.check_output([dump, '--dump-ptx', str(f)], text=True)
assert '.entry' not in ptx and '.version' not in ptx
assert sum(a != b for a, b in zip(raw, new)) == 8
result = dict(status='STATIC PASS; runtime golden and active-mask checks required',
    original_sha256=hashlib.sha256(raw).hexdigest(), matched_sha256=hashlib.sha256(new).hexdigest(),
    changes=changes, all_control_words_unchanged=True, no_code_motion=True,
    no_ptx_fallback=True, start_clock='0x3ee0', end_clock='0x48d0',
    start_active_mask='0x3ed0 VOTE', wait_active_mask='0x4880 VOTE',
    wait='0x48a0', fallback_branch='0x48b0',
    runtime_wait_masks=[1, 4294967295], runtime_flags=[0, 7],
    limitations=['Only final wait participation is varied; intermediate notifications accumulate in one phase',
        'Reconnection and mask-selection instructions are included in the timed bracket',
        'Fixed accumulator addresses and no producer/consumer feedback, softmax or loader',
        'Do not transfer a stream intercept to per-tile FA latency'])
(p / 'mma_wait_width_patch_audit.json').write_text(json.dumps(result, indent=2))
print('MMA_WAIT_WIDTH_STATIC_PASS')
