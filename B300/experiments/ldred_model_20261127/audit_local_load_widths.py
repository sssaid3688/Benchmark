from pathlib import Path
import subprocess,json,re,hashlib
p=Path(__file__).resolve().parent
s=(p/'local_load_widths.sass').read_text()
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
results=[]
for part in s.split('Function : ')[1:]:
    width=int(re.search(r'ILi0ELi(\d+)E',part)[1])
    xs=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,part)]
    loads=[x for x in xs if x['asm'].startswith('LDL')]
    assert len(loads)==width and all(x['asm'].startswith('LDL.64 ') for x in loads)
    regs=[re.fullmatch(r'LDL\.64 R(\d+), \[R(\d+)\]',x['asm']) for x in loads]
    assert all(regs) and all(regs[j+1][2]==regs[j][1] for j in range(width-1))
    clocks=[x['pc'] for x in xs if 'SR_CLOCKLO' in x['asm']];assert len(clocks)==2
    branches=[]
    for x in xs:
        m=re.fullmatch(r'BRA.U UP0, 0x([0-9a-f]+)',x['asm'])
        if m and loads[-1]['pc']<x['pc']<clocks[1] and clocks[0]<int(m[1],16)<=loads[0]['pc']:
            branches.append((x,int(m[1],16)))
    assert len(branches)==1
    branch,begin=branches[0];end=branch['pc']+16
    body=[x for x in xs if begin<=x['pc']<end]
    prefix=[x for x in body if x['pc']<loads[0]['pc']]
    if prefix:
        assert len(prefix)==1 and prefix[0]['asm']==f'IMAD.MOV.U32 R{regs[0][2]}, RZ, RZ, R{regs[-1][1]}'
    else:assert regs[-1][1]==regs[0][2]
    assert len([x for x in body if x['asm'].startswith('IADD3 ')])==width//2
    assert not any('STL' in x['asm'] or 'CALL' in x['asm'] for x in body)
    (p/f'local_load_width{width}.sass').write_text('Function : '+part)
    results.append(dict(width=width,body_start=hex(begin),body_end_exclusive=hex(end),instructions=len(body),ldl64=len(loads),checksum_iadd3=width//2,prefix_copy=[x['asm'] for x in prefix],all_loads_form_one_loop_carried_address_chain=True))
ptx=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-ptx',str(p/'local_load_widths')],text=True)
assert '.entry' not in ptx and '.version' not in ptx
old=[m.groups() for m in re.finditer(pat,(p/'local_load_default.sass').read_text())]
new=[m.groups() for m in re.finditer(pat,(p/'local_load_width64.sass').read_text())]
assert old==new
out=dict(status='STATIC PASS; runtime golden checks pending',
    executable_sha256=hashlib.sha256((p/'local_load_widths').read_bytes()).hexdigest(),
    source_sha256=hashlib.sha256((p/'local_load_widths.cu').read_bytes()).hexdigest(),
    no_ptx_fallback=True,width64_whole_device_kernel_matches_previous=True,kernels=results,
    audit_refinement='Initial check expected loop-carried pointer in the same register; width128 has a verified extra copy before its first load. No failed GPU run.',
    limitation='Different width instantiations use different schedules/register allocations; model all explicit instructions before interpreting slope/intercept')
(p/'local_load_widths_static_audit.json').write_text(json.dumps(out,indent=2))
print('WIDTH_STATIC_PASS',results)
