"""Compile a common ready-barrier stream, then change only each test mode bit."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest();nv='/usr/local/cuda-13.0/bin/'
exe=p/'ready_wait_test';assert not exe.exists()
command=[nv+'nvcc','-std=c++17','-O3','-gencode=arch=compute_103a,code=sm_103a',str(p/'ready_wait_mode.cu'),'-o',str(exe)]
r=subprocess.run(command,capture_output=True,text=True);(p/'ready_wait_mode_build.log').write_text(r.stdout+r.stderr);assert r.returncode==0,r.stderr
pattern=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pattern,s)]
encode=lambda xs:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
reference=(p/'wait_mode_encoding.sass').read_text();rs=parse(reference)
try_ref=next(x for x in rs if x['asm'].startswith('SYNCS.PHASECHK.TRANS64.TRYWAIT'))
test_ref=next(x for x in rs if x['asm'].startswith('@!P0 SYNCS.PHASECHK.TRANS64 '))
# Compiler-generated matched address/phase operands establish the semantic mode
# field. Predicate and scheduler fields differ, so exclude only those fields.
assert (try_ref['lo'] & ~(15<<12))==(test_ref['lo'] & ~(15<<12))
mask=(1<<41)-1;assert (try_ref['hi']^test_ref['hi'])&mask==256
sass=subprocess.check_output([nv+'cuobjdump','--dump-sass',str(exe)],text=True);(p/'ready_wait_test.sass').write_text(sass)
assert sass.count('Function :')==1;xs=parse(sass);targets=[x for x in xs if x['asm'].startswith('SYNCS.PHASECHK.TRANS64 ')]
assert len(targets)==64 and not any('.TRYWAIT' in x['asm'] for x in xs)
assert not any(re.match(r'(?:@\S+ )?(?:LDL|STL)',x['asm']) for x in xs)
raw=exe.read_bytes();code=encode(xs);assert raw.count(code)==1
ys=[]
for x in xs:
    y=dict(x)
    if x in targets:
        assert not x['hi']&256;y['hi']|=256;y['asm']=x['asm'].replace('SYNCS.PHASECHK.TRANS64 ','SYNCS.PHASECHK.TRANS64.TRYWAIT ',1)
    ys.append(y)
new=raw.replace(code,encode(ys));assert len(new)==len(raw) and sum(a!=b for a,b in zip(raw,new))==64
paired=p/'ready_wait_try';paired.write_bytes(new);paired.chmod(exe.stat().st_mode)
dis=subprocess.check_output([nv+'cuobjdump','--dump-sass',str(paired)],text=True);(p/'ready_wait_try.sass').write_text(dis);assert parse(dis)==ys
resources=[subprocess.check_output([nv+'cuobjdump','--dump-resource-usage',str(f)],text=True) for f in [exe,paired]]
assert resources[0]==resources[1]
assert all('.entry' not in subprocess.check_output([nv+'cuobjdump','--dump-ptx',str(f)],text=True) for f in [exe,paired])
assert 'LOCAL:0' in resources[0] and 'STACK:0' in resources[0]
audit=dict(status='STATIC PASS; runtime full-output validation still required',command=command,
           same_complete_device_code_except_64_mode_bits=True,only_change='bit8 of upper64 instruction word; TEST_WAIT to TRYWAIT',
           raw_byte_differences=64,reference_sha256=sha((p/'wait_mode_encoding.cubin').read_bytes()),reference_instructions=[try_ref,test_ref],
           code_instructions=len(xs),targets=targets,resource_usage=resources[0],no_PTX_fallback=True,
           variants=[dict(arm=arm,filename=f.name,sha256=sha(f.read_bytes())) for arm,f in [('test',exe),('try',paired)]],
           plan=dict(warmups=10,samples=10,training_iterations=[16,256],heldout_iterations=[64],active_warps=[1,4,8,16],
                     order=['test','try','try','test'],inside_loop_tests=64,smoke_states=[0,1],
                     conditions='One512-thread CTA with total CUDA-reported179632shared; runtime active warps; ready=true for timed slopes',
                     predeclared_comparison='Compare dependency-stream slopes; do not call complete stream a single-instruction latency. No native FA modification unless independent result merits it.'),
           full_FA_timing_used=False,SourceCounters=False,globaltimer=False)
(p/'ready_wait_mode_static_audit.json').write_text(json.dumps(audit,indent=2)+'\n')
print('READY_WAIT_STATIC_PASS',len(targets),resources[0],flush=True)
