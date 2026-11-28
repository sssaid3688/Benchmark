"""Prove the same-value C-source control changes only one byte per F2FP."""
from pathlib import Path
import re,json,hashlib,subprocess
p=Path(__file__).resolve().parent
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def parse(name):
    s=(p/name).read_text()
    return {sec.splitlines()[0].strip():[(int(m[1],16),m[2].strip(),int(m[3],16),int(m[4],16)) for m in re.finditer(pat,sec)] for sec in s.split('Function : ')[1:]}
a=parse('fp8_overlap_pure.sass');b=parse('fp8_overlap_normal_pure.sass');assert a.keys()==b.keys();changes=[]
for name,xs in a.items():
    ys=b[name];assert len(xs)==len(ys)
    for x,y in zip(xs,ys):
        if x==y:continue
        assert x[0]==y[0] and x[2]==y[2] and x[3]>>8==y[3]>>8,(name,x,y)
        m=re.fullmatch(r'F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C (R\d+), \1, (R\d+), RZ',x[1]);assert m
        assert y[1]==x[1][:-2]+m[2] and x[3]&255==255 and y[3]&255==int(m[2][1:])
        changes.append(dict(kernel=name,pc=hex(x[0]),before=x[1],after=y[1]))
assert len(changes)==384
resources={}
for key,file in [('rz','fp8_overlap_pure.cubin'),('register','fp8_overlap_normal_pure.cubin')]:
    r=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-resource-usage',str(p/file)],text=True)
    (p/('fp8_overlap_'+key+'_resources.txt')).write_text(r);resources[key]=r
assert resources['rz']==resources['register']
record=dict(status='STATIC PASS: exactly one C-source byte per F2FP, all other native words/PCs identical',changes=changes,
    common_driver_sha256=hashlib.sha256((p/'fp8_overlap_probe_driver').read_bytes()).hexdigest(),
    rz_cubin_sha256=hashlib.sha256((p/'fp8_overlap_pure.cubin').read_bytes()).hexdigest(),
    register_cubin_sha256=hashlib.sha256((p/'fp8_overlap_normal_pure.cubin').read_bytes()).hexdigest(),
    resource_usage_identical=True,all_native_control_words_identical_except_operand_byte=True,
    common_input='Original driver: CVT group y=j+2, low16=0. RZ and register C contribute identical zero upper output half.',
    inference='Isolate source-register operand cost, not normal versus subnormal value cost',
    timing_status='See fp8_resource_audit.json for the separately validated runtime result')
(p/'fp8_overlap_c_operand_audit.json').write_text(json.dumps(record,indent=2)+'\n')
print('FP8_C_SOURCE_ONLY_STATIC_PASS')
