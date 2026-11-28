"""Swap FMA B/C register fields only; both runtime values are exactly1.

This distinguishes a physical-index-only explanation from an interaction
with operand position/reuse. No timing-derived FA parameter is introduced.
"""
from pathlib import Path
import hashlib, json, re, struct, subprocess
p = Path(__file__).resolve().parent
dump = '/usr/local/cuda-13.0/bin/cuobjdump'
base = json.loads((p / 'fp8_read_controls_static_audit.json').read_text())
slot = json.loads((p / 'fp8_read_slot_controls_static_audit.json').read_text())
variants = base['variants'] + slot['variants']
pat = r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse = lambda s: [dict(pc=int(m[1],16), asm=m[2].strip(), lo=int(m[3],16), hi=int(m[4],16)) for m in re.finditer(pat,s)]
encode = lambda rows: b''.join(struct.pack('<QQ', x['lo'], x['hi']) for x in rows)
name = '_Z11fp8_overlapILi3ELi1EEvPKmPmS2_iiffff'
records = []
for c in ['rz','r4','r5']:
    for mode in ['original','off','b_off','c_off']:
        v = next(v for v in variants if (v['c_source'],v['fma_reuse']) == (c,mode))
        src = p / v['filename']; raw = src.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == v['sha256']
        sections = {s.splitlines()[0].strip():parse(s) for s in src.with_suffix('.sass').read_text().split('Function : ')[1:]}
        xs = sections[name]; ys = []; pcs = []
        for x in xs:
            y = dict(x)
            if x['asm'].startswith('FFMA2.'):
                m = re.fullmatch(r'(FFMA2.FTZ R\d+, R\d+.F32x2.HI_LO, )R4(\.reuse)?\.F32, R5(\.reuse)?\.F32',x['asm'])
                assert m and (x['lo'] >> 32) & 255 == 4 and x['hi'] & 255 == 5
                y['lo'] = (x['lo'] & ~(255 << 32)) | (5 << 32)
                y['hi'] = (x['hi'] & ~255) | 4
                y['asm'] = m[1]+'R5'+(m[2] or '')+'.F32, R4'+(m[3] or '')+'.F32'
                assert ((y['lo'] ^ x['lo']) & ~(255 << 32)) == 0
                assert ((y['hi'] ^ x['hi']) & ~255) == 0
                pcs.append(hex(x['pc']))
            ys.append(y)
        assert len(pcs) == 128 and raw.count(encode(xs)) == 1
        out = raw.replace(encode(xs),encode(ys))
        assert len(out) == len(raw) and sum(a!=b for a,b in zip(raw,out)) == 256
        stem = f'fp8_fma_source_swap_{c}_{mode}'
        f = p / (stem+'.cubin'); assert not f.exists(); f.write_bytes(out)
        sass = subprocess.check_output([dump,'--dump-sass',str(f)],text=True)
        f.with_suffix('.sass').write_text(sass)
        expected = dict(sections); expected[name] = ys
        assert {s.splitlines()[0].strip():parse(s) for s in sass.split('Function : ')[1:]} == expected
        assert subprocess.check_output([dump,'--dump-resource-usage',str(f)],text=True) == subprocess.check_output([dump,'--dump-resource-usage',str(src)],text=True)
        ptx = subprocess.check_output([dump,'--dump-ptx',str(f)],text=True)
        assert '.entry' not in ptx and '.version' not in ptx
        records.append(dict(c_source=c,fma_reuse=mode,swapped=True,filename=f.name,
                            sha256=hashlib.sha256(out).hexdigest(),baseline_filename=src.name,baseline_sha256=v['sha256'],
                            changed_pcs=pcs,changed_bytes=256,only_B_C_register_fields_changed=True,
                            all_control_fields_unchanged=True,resource_usage_identical=True,no_ptx_fallback=True))
# Fresh baselines establish that the earlier behavior remains reproducible.
for c in ['rz','r4','r5']:
    v = next(v for v in variants if (v['c_source'],v['fma_reuse']) == (c,'original'))
    records.append(dict(v,swapped=False))
result = dict(status='STATIC PASS; runtime golden required',variants=records,
              driver=base['driver'],driver_sha256=base['driver_sha256'],full_FA_timing_used=False,
              runtime_equal_operands='Common existing host passes mul=1 and add=1; FMA arithmetic identical after source swap',
              prospective_predictions={
                  'physical_index_only':'Original R5-minus-R4 mixed gap stays positive after FMA B/C swap',
                  'operand_position_coupled':'Original R5-minus-R4 mixed gap reverses after FMA B/C swap',
                  'off_control':'With both reuse bits cleared, R4 and R5 remain close; any large new gap rejects this control expectation'},
              inference_limit='Neither outcome alone proves bank count, cache replacement, or a universal per-CVT service cost')
(p / 'fp8_fma_source_swap_static_audit.json').write_text(json.dumps(result,indent=2)+'\n')
print('SOURCE_SWAP_STATIC_PASS',len(records))
