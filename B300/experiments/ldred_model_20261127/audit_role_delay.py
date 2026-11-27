from collections import Counter
import hashlib,json,re,subprocess
from run_ablation import OUT,BIN
exe=BIN/'b300_fa_role_delay'
sass=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(exe)],text=True)
audit={'sha256':hashlib.sha256(exe.read_bytes()).hexdigest(),'kernels':{}}
for mask,suffix in [('ResidualMask',''),('NoMask','_nomask')]:
    matches=[s for s in sass.split('Function :')[1:] if mask in s.splitlines()[0]
             and 'IndividualTileScheduler' in s.splitlines()[0]
             and 'VariableLength' not in s.splitlines()[0]
             and 'Sm100FmhaFwdKernel' in s.splitlines()[0]]
    assert len(matches)==1
    section=matches[0];(OUT/f'role_delay{suffix}.sass').write_text(section)
    def parse(s):return [(int(p,16),a.strip()) for p,a in re.findall(r'/\*([0-9a-f]+)\*/\s+([^;]+);',s)]
    ins=parse(section);base=parse((OUT/f'ldred32{suffix}.sass').read_text())
    def counts(ins):return Counter(re.sub(r'^@!?[A-Z0-9]+\s+','',a).split()[0] for _,a in ins)
    a,b=counts(ins),counts(base)
    differences={k:a[k]-b[k] for k in a.keys()|b.keys() if a[k]!=b[k]}
    clocks=[(hex(p),a) for p,a in ins if 'SR_CLOCKLO' in a]
    assert len(clocks)==(8 if mask=='ResidualMask' else 6),clocks
    # Check retained arithmetic and all TensorCore/TMEM operations. Instruction
    # allocation/scheduling may differ from native A; SAME probe binary is used
    # across all sensitivity settings, and native-vs-probe baseline is measured.
    important={k:v for k,v in differences.items() if k.startswith(
        ('MUFU','FFMA','FADD','FMUL','FMNMX','F2FP','UTCQMMA','UTCCP','LDTM','STTM'))}
    audit['kernels'][mask]={'instructions':len(ins),'clock_reads':clocks,
        'all_opcode_differences_from_native':differences,
        'arithmetic_and_tensor_differences_from_native':important}
(OUT/'role_delay_audit.json').write_text(json.dumps(audit,indent=2))
print(json.dumps(audit,indent=2))
