"""Inspect compiler consequences of a source-level Load-only register control."""
from pathlib import Path
import hashlib,json,re
P=Path(__file__).resolve().parent
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def parse(n):
    return [dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16))
            for m in re.finditer(pat,(P/f'loader_register_r{n}.residual.sass').read_text())]
a,b=parse(32),parse(48)
def norm(s):
    # Only direct control-flow addresses, never arithmetic immediates or data addresses.
    if re.search(r'\b(?:BRA(?:\.U|\.DIV)?|CALL\.REL\.NOINC|BSSY|WARPSYNC\.COLLECTIVE)\b',s):
        return re.sub(r'0x[0-9a-f]+$', '<relocated_target>',s)
    return s
def compare(lo,hi,newlo,newhi,exceptions=()):
    aa=[x for x in a if lo<=x['pc']<hi];bb=[x for x in b if newlo<=x['pc']<newhi]
    assert len(aa)==len(bb),(hex(lo),len(aa),len(bb))
    differences=[]
    for x,y in zip(aa,bb):
        if norm(x['asm'])!=norm(y['asm']) or x['hi']!=y['hi']:
            differences.append(dict(old=x,new=y))
    unexpected=[r for r in differences if r['old']['pc'] not in exceptions]
    return dict(old_range=[hex(lo),hex(hi)],new_range=[hex(newlo),hex(newhi)],
                instructions=len(aa),differences=differences,unexpected=unexpected)
regions={
    'common_MMA_correction_softmax_empty':compare(0,0xd2e0,0,0xd2e0,exceptions=(0x10,)),
    'epilogue_main':compare(0x106a0,0x11c90,0x105b0,0x11ba0),
    'nonloader_cold_helpers_before':compare(0x11c90,0x12900,0x11ba0,0x12810),
    'epilogue_cold_helpers_after':compare(0x132a0,0x13390,0x131b0,0x132a0),
    'common_return_trap':compare(0x13390,0x13400,0x132a0,0x13310),
}
build=json.loads((P/'loader_register_build_results.json').read_text())
result=dict(status='static audit',source_factor='Load role register budget 32 -> 48 only',
            compiler_changes='Loader register allocation, scheduling and spills; common stack 88 -> 24 bytes; address relocation',
            regions=regions,baseline_device_words_identical=build[0]['baseline_device_words_identical'],
            registersPerThread=[128,128],sharedStaticBytes=[1024,1024],stackBytes=[88,24],
            loader_ldl_sites=[8,0],loader_stl_sites=[8,0],
            loader_hot_spills_per_four_KV=[10,0],
            register_controls=[r['register_control_instructions'] for r in build],
            residual_sass_sha256={str(n):hashlib.sha256((P/f'loader_register_r{n}.residual.sass').read_bytes()).hexdigest() for n in [32,48]},
            limits=['Source-level single factor, NOT a one-instruction binary ablation.',
                    'Loader scheduling and allocation change together; timing cannot isolate pure memory latency.',
                    'Direct control-flow target operands are normalized for this comparison; no algorithmic source change.',
                    'Native ResidualMask audited here; aligned NoMask additionally covered by golden verification.'])
result['pass']=result['baseline_device_words_identical'] and all(not r['unexpected'] for r in regions.values())
(P/'loader_register_static_audit.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k not in ['regions','register_controls']},indent=2))
for name,r in regions.items():
    print(name,r['instructions'],'unexpected',len(r['unexpected']))
    if r['unexpected']:print(json.dumps(r['unexpected'][:10],indent=2))
assert result['pass'],'Unexpected effects outside Load role: inspect before GPU launch'
