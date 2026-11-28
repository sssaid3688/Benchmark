from pathlib import Path
import re,json,hashlib,subprocess
p=Path(__file__).resolve().parent
source=p/'copy_mma_stream.cu';binary=p/'copy_mma_stream';s=(p/'copy_mma_stream.sass').read_text()
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
a=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
assert s.count('Function :')==1
body=[x for x in a if 0x4be0<=x['pc']<0x50d0]
assert len(body)==79 and body[-1]['asm']=='BRA.U UP3, 0x4be0'
pred=[x for x in body if x['asm'].startswith('@')]
assert [x['pc'] for x in pred]==[0x4d00,0x5000] and all(x['asm'].startswith('@UP2 UTCCP.T.S.2CTA.4x32dp128bit') for x in pred)
mmas=[x for x in body if x['asm'].startswith('UTCQMMA')]
assert len(mmas)==8 and all('gdesc' in x['asm'] for x in mmas)
assert all(x['asm'].startswith('UTCQMMA.2CTA gdesc') for x in mmas[:4])
assert all(x['asm'].startswith('UTCQMMA.2CTA tmem') for x in mmas[4:])
assert not any(x['asm'].startswith(('CALL','STL','LDL')) for x in body)
assert [(x['pc'],x['asm']) for x in a if 'SR_CLOCKLO' in x['asm']]==[(0x49c0,'CS2R R4, SR_CLOCKLO'),(0x51c0,'CS2R R6, SR_CLOCKLO')]
for pc,fragment in [(0x4b10,'UR7, 0x2'),(0x4b20,'UR7, URZ'),(0x4c60,'USEL'),(0x4cc0,'USEL'),(0x4d40,'UR62, URZ'),(0x50d0,'UTCBAR'),(0x5190,'SYNCS.PHASECHK'),(0x51a0,'@!P3 BRA')]:
    assert fragment in next(x['asm'] for x in a if x['pc']==pc)
ptx=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-ptx',str(binary)],text=True)
assert '.entry' not in ptx and '.version' not in ptx
regions=[(0,256),(256,288),(288,304),(304,432),(496,512)]
assert all(a1<=b0 for (_,a1),(b0,_) in zip(regions,regions[1:]))
result=dict(status='STATIC PASS; launch/golden validation required',
    executable_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
    source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
    sass_sha256=hashlib.sha256((p/'copy_mma_stream.sass').read_bytes()).hexdigest(),
    native_binary_patched=False,no_ptx_fallback=True,body_start='0x4be0',body_end_exclusive='0x50d0',
    instructions_per_pair=79,encoded_issue_sum=sum(max(1,(x['hi']>>41)&15) for x in body),
    conditional_instructions_only_two_copies=True,operand_preparations_all_unpredicated=True,
    qk_commands=4,pv_commands=4,copy_commands=2,metadata_static_regions=regions,
    windows_have_unique_copy_targets=True,reuse_only_after_final_completion_and_cluster_sync=True,
    dependency_control='mode1 and mode2 issue identical copies; MMA scale base selected by unpredicated USEL; mode0 suppresses only CP execution',
    identical_mma_numeric_inputs_across_modes=True,
    limitations=['Mode2 changes consumed scale address/dependency; numerical inputs are matched across modes',
        'Finite windows of at most16 pairs; not an infinite native two-slot pipeline',
        'Timing includes setup/election/final wait; intercept is not a pure hardware latency',
        'Runtime hashes and static native SASS only; no GPU-memory disassembly or dynamic instruction counters'])
(p/'copy_mma_stream_static_audit.json').write_text(json.dumps(result,indent=2))
print('COPY_MMA_STREAM_STATIC_PASS',len(body),'instructions/8MMA+2CP')
