"""Compile isolated loader-only register controls; never launches GPU kernels."""
from pathlib import Path
import difflib,hashlib,json,re,shlex,shutil,struct,subprocess
ROOT=Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model')
OUT=ROOT/'B300/experiments/ldred_model_20261127';SOURCE=ROOT/'B300/b200_blackwell_fmha_mxfp8'
BUILD=Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8')
WORK=Path('/tmp/b300_fa_loader_register_20261128');WORK.mkdir(exist_ok=False)
NV='/usr/local/cuda/bin/';sha=lambda b:hashlib.sha256(b).hexdigest()
parent=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
assert parent=='67dfc9befe3d6d68e3fef4b414ba6774fc7b5348'
names=subprocess.check_output(['git','ls-files','B300/b200_blackwell_fmha_mxfp8'],cwd=ROOT,text=True).splitlines()
copied={}
for n in names:
    src=ROOT/n
    if src.suffix not in ['.cu','.cuh','.hpp','.h','.cpp','.inl','.hh','.inc']:continue
    rel=src.relative_to(SOURCE);dst=WORK/'src'/rel;dst.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(src,dst);copied[str(rel)]=sha(src.read_bytes())
relative='kernel/sm100_fmha_fwd_kernel_mxfp8_pvmx.hpp';target=WORK/'src'/relative
old=target.read_text()
needle='else if (role == WarpRole::Load) {\n      warpgroup_reg_set<NumRegsOther>();'
replacement='''else if (role == WarpRole::Load) {
#if defined(MXFP8_MODEL_LOAD_REGS)
      warpgroup_reg_set<MXFP8_MODEL_LOAD_REGS>();
#else
      warpgroup_reg_set<NumRegsOther>();
#endif'''
assert old.count(needle)==1 and 'MXFP8_MODEL_LOAD_REGS' not in old
new=old.replace(needle,replacement);target.write_text(new)
diff=''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile=relative,tofile='isolated/'+relative))
(OUT/'loader_register_source_patch.diff').write_text(diff)
flags_path=BUILD/'CMakeFiles/b300_fa_ldred32.dir/flags.make'
flags=flags_path.read_text();get=lambda n:shlex.split(re.search(r'^'+n+r' = (.*)$',flags,re.M)[1])
defines=get('CUDA_DEFINES');includes=get('CUDA_INCLUDES');cuda_flags=get('CUDA_FLAGS')
assert '-DMXFP8_WS_REGSM' in defines and '-DMXFP8_REGSM_SOFTMAX=184' in defines
assert not any(x.startswith('-DMXFP8_REGSM_OTHER') for x in defines)
custom='--use_fast_math -lineinfo -ftemplate-backtrace-limit=0'
assert custom in flags
link=shlex.split((BUILD/'CMakeFiles/b300_fa_ldred32.dir/link.txt').read_text())
objects=shlex.split((BUILD/'CMakeFiles/b300_fa_ldred32.dir/objects1.rsp').read_text())
assert objects==['CMakeFiles/b300_fa_ldred32.dir/b200_blackwell_fmha.cu.o']
pattern=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pattern,s)]
encode=lambda xs:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
native=encode(parse((OUT/'ldred32.sass').read_text()))
plan=dict(status='Frozen compile-only loader-register control',parent=parent,workdir=str(WORK),copied_source_sha256=copied,
          modified_header=relative,original_header_sha256=copied[relative],modified_header_sha256=sha(target.read_bytes()),
          only_source_change='Load-role warpgroup register budget; MMA/softmax/correction/epilogue budgets and algorithm unchanged',
          load_budgets=[32,48],baseline_other_budget=32,softmax_budget=184,correction_budget=96,empty_budget=24,
          register_totals={str(n):8*32*184+4*32*96+2*32*32+32*n+32*24 for n in [32,48]},
          compile_flags_source_sha256=sha(flags_path.read_bytes()),GPU_launches=0,full_FA_timing_used_for_theory=False,
          required_static_gate='Rebuilt32 must contain every audited native ResidualMask instruction word unchanged before GPU tests.')
assert max(plan['register_totals'].values())<=65536
(OUT/'loader_register_build_plan.json').write_text(json.dumps(plan,indent=2)+'\n')
results=[];baseline_symbol=None
for budget in plan['load_budgets']:
    key=f'loader_register_r{budget}';obj=WORK/(key+'.o');exe=WORK/key
    command=[NV+'nvcc',*defines,*includes,*cuda_flags,*shlex.split(custom),f'-DMXFP8_MODEL_LOAD_REGS={budget}',
             '-x','cu','-c',str(WORK/'src/b200_blackwell_fmha.cu'),'-o',str(obj)]
    print('COMPILE_ONLY',budget,flush=True)
    r=subprocess.run(command,cwd=BUILD,text=True,capture_output=True)
    (OUT/(key+'.build.log')).write_text(r.stdout+r.stderr)
    assert r.returncode==0,r.stderr[-5000:]
    linkcmd=[str(obj) if x=='@CMakeFiles/b300_fa_ldred32.dir/objects1.rsp' else str(exe) if x=='b300_fa_ldred32' else x for x in link]
    r=subprocess.run(linkcmd,cwd=BUILD,text=True,capture_output=True)
    (OUT/(key+'.link.log')).write_text(r.stdout+r.stderr);assert r.returncode==0,r.stderr
    full=subprocess.check_output([NV+'cuobjdump','--dump-sass',str(exe)],text=True)
    (OUT/(key+'.all.sass')).write_text(full)
    resource=subprocess.check_output([NV+'cuobjdump','--dump-resource-usage',str(exe)],text=True)
    (OUT/(key+'.resources')).write_text(resource)
    blocks=re.split(r'(?=\t\tFunction :)',full)
    if budget==32:
        candidates=[b for b in blocks if native in encode(parse(b))]
        assert len(candidates)==1,'Rebuilt32 does not reproduce audited device words; stop before any GPU launch'
        baseline_symbol=candidates[0].splitlines()[0].strip().removeprefix('Function : ')
        selected=candidates[0];assert exe.read_bytes().count(native)==1
    else:
        candidates=[b for b in blocks if b.splitlines() and b.splitlines()[0].strip()=='Function : '+baseline_symbol]
        assert len(candidates)==1;selected=candidates[0]
    (OUT/(key+'.residual.sass')).write_text(selected)
    xs=parse(selected);counts={}
    for x in xs:
        op=re.sub(r'^@!?\w+\s+','',x['asm']).split()[0];counts[op]=counts.get(op,0)+1
    rec=dict(budget=budget,binary=str(exe),binary_sha256=sha(exe.read_bytes()),compile_command=command,link_command=linkcmd,
             residual_symbol=baseline_symbol,residual_instruction_count=len(xs),opcode_counts=counts,
             register_control_instructions=[x for x in xs if 'USETMAXREG' in x['asm']],
             baseline_device_words_identical=(budget==32),GPU_launches=0)
    results.append(rec);(OUT/'loader_register_build_results.json').write_text(json.dumps(results,indent=2)+'\n')
    print('LOADER_REGISTER_COMPILED',budget,'words',len(xs),'LDL',sum(v for k,v in counts.items() if k.startswith('LDL')),'STL',sum(v for k,v in counts.items() if k.startswith('STL')),flush=True)
for n,h in copied.items():assert sha((SOURCE/n).read_bytes())==h,'Original source changed during build'
print('BOTH_COMPILED_ONLY; inspect compiler effects before any accuracy/performance run',flush=True)
