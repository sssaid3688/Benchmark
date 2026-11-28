from pathlib import Path
import re,json,hashlib,subprocess
p=Path(__file__).resolve().parent
s=(p/'local_load_probe.sass').read_text()
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
sections=s.split('Function : ')[1:]
parsed=[[m.groups() for m in re.finditer(pat,part)] for part in sections]
assert len(parsed)==3 and parsed[0]==parsed[1]==parsed[2]
part=next(v for v in sections if 'ILi0E' in v.splitlines()[0])
(p/'local_load_default.sass').write_text('Function : '+part)
xs=[dict(pc=int(pc,16),asm=a.strip(),lo=int(lo,16),hi=int(hi,16)) for pc,a,lo,hi in parsed[0]]
assert [x['pc'] for x in xs if 'SR_CLOCKLO' in x['asm']]==[0x4c0,0xbb0]
body=[x for x in xs if 0x570<=x['pc']<0xba0]
loads=[x for x in body if x['asm'].startswith('LDL')]
assert len(body)==99 and len(loads)==64
regs=[re.fullmatch(r'LDL\.64 R(\d+), \[R(\d+)\]',x['asm']) for x in loads]
assert all(regs)
assert all(regs[j+1][2]==regs[j][1] for j in range(63))
assert regs[-1][1]==regs[0][2]
assert body[-1]['asm']=='BRA.U UP0, 0x570'
assert len([x for x in body if x['asm'].startswith('IADD3 ')])==32
assert not any('STL' in x['asm'] or 'CALL' in x['asm'] for x in body)
ptx=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-ptx',str(p/'local_load_probe')],text=True)
assert '.entry' not in ptx and '.version' not in ptx
result=dict(status='STATIC PASS; runtime golden checks pending',
    executable_sha256=hashlib.sha256((p/'local_load_probe').read_bytes()).hexdigest(),
    source_sha256=hashlib.sha256((p/'local_load_probe.cu').read_bytes()).hexdigest(),
    all_three_cache_spellings_native_identical=True,cache_modifiers_not_retained=True,
    default_only_runtime=True,no_ptx_fallback=True,body_start='0x570',body_end_exclusive='0xba0',
    instructions=99,dependent_ldl64=64,checksum_iadd3=32,
    all_loads_form_one_loop_carried_address_chain=True,
    spill_stores_or_calls_in_timed_loop=False,
    limitations=['Native LDL.LU is not reproduced: PTX cache modifiers compiled to identical default LDL.64',
        'Loop includes checksum and branch work; do not divide by 64 and call it pure latency without a control/data-dependency model',
        'One CTA, native-like full-warp coalescing and dynamic shared bytes; cache/traffic state still differs from full FA'])
(p/'local_load_static_audit.json').write_text(json.dumps(result,indent=2))
print('LOCAL_LOAD_STATIC_PASS',len(body),'instructions',len(loads),'dependent LDL.64')
