"""Prospective B-only/C-only reuse clearing, exact one-bit mutations."""
from pathlib import Path
import re,struct,json,hashlib,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
a=json.loads((p/'fp8_read_controls_static_audit.json').read_text())
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
enc=lambda rows:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in rows)
records=[]
for c in ['rz','r4','r5']:
    base=next(v for v in a['variants'] if v['c_source']==c and v['fma_reuse']=='original')
    src=p/base['filename'];raw=src.read_bytes();assert hashlib.sha256(raw).hexdigest()==base['sha256']
    sections={s.splitlines()[0].strip():parse(s) for s in src.with_suffix('.sass').read_text().split('Function : ')[1:]}
    name='_Z11fp8_overlapILi3ELi1EEvPKmPmS2_iiffff';xs=sections[name]
    resources=subprocess.check_output([dump,'--dump-resource-usage',str(src)],text=True)
    for mode,bit,reg in [('b_off',59,'R4'),('c_off',60,'R5')]:
        ys=[];changed=[]
        for x in xs:
            y=dict(x)
            if x['asm'].startswith('FFMA2.'):
                y['hi']&=~(1<<bit);y['asm']=y['asm'].replace(reg+'.reuse',reg)
                if y!=x:
                    assert y['lo']==x['lo'] and (x['hi']^y['hi'])==(1<<bit)
                    changed.append(hex(x['pc']))
            ys.append(y)
        assert len(changed)==106 and raw.count(enc(xs))==1
        out=raw.replace(enc(xs),enc(ys));assert sum(a!=b for a,b in zip(raw,out))==106
        stem=f'fp8_read_controls_{c}_{mode}';f=p/(stem+'.cubin');f.write_bytes(out)
        dis=subprocess.check_output([dump,'--dump-sass',str(f)],text=True);f.with_suffix('.sass').write_text(dis)
        expected=dict(sections);expected[name]=ys
        assert {s.splitlines()[0].strip():parse(s) for s in dis.split('Function : ')[1:]}==expected
        assert subprocess.check_output([dump,'--dump-resource-usage',str(f)],text=True)==resources
        ptx=subprocess.check_output([dump,'--dump-ptx',str(f)],text=True);assert '.entry' not in ptx
        records.append(dict(c_source=c,fma_reuse=mode,filename=f.name,sha256=hashlib.sha256(out).hexdigest(),
            baseline_sha256=base['sha256'],changed_bits=106,bit_in_high_word=bit,changed_pcs=changed,
            all_other_bits_and_metadata_unchanged=True,no_ptx_fallback=True,resource_usage_identical=True))
result=dict(status='STATIC PASS; numerical checks required',variants=records,driver=a['driver'],driver_sha256=a['driver_sha256'],
    prospective_hypothesis='If shared operand-slot cache eviction explains the parity interaction, clearing C reuse should hurt RZ/even-C more than odd-C; B-only control checks slot specificity',
    quantitative_H0_not_fitted=True,full_fa_timing_used=False,
    reference='https://arxiv.org/html/2503.20481v1#S5.SS3.SSS1',
    reference_scope='Ampere/Turing reverse engineering; transfer to B300 is being tested, not assumed')
(p/'fp8_read_slot_controls_static_audit.json').write_text(json.dumps(result,indent=2)+'\n')
print('FP8_READ_SLOT_CONTROLS_STATIC_PASS',len(records))
