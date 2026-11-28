"""Compile artifacts remain untouched; create an experimental native schedule control."""
from pathlib import Path
import hashlib,json,re,struct,subprocess
P=Path(__file__).resolve().parent
sha=lambda b:hashlib.sha256(b).hexdigest()
audit=json.loads((P/'loader_register_static_audit.json').read_text())
build=json.loads((P/'loader_register_build_results.json').read_text())
assert not audit['pass'] # preserve initial rejection, explicitly account for consequences below
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def parse(path):
    return [dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,path.read_text())]
a=parse(P/'loader_register_r32.residual.sass');b=parse(P/'loader_register_r48.residual.sass')
encode=lambda rows:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in rows)
oldcode=encode(b);newcode=bytearray(oldcode);changes=[]
allowed_asm={0x10,0x11c20,0x11c50}
def norm(s):
    if re.search(r'\b(?:BRA(?:\.U|\.DIV)?|CALL\.REL\.NOINC|BSSY|WARPSYNC\.COLLECTIVE)\b',s):
        return re.sub(r'0x[0-9a-f]+$', '<relocated_target>',s)
    return s
for name,r in audit['regions'].items():
    for d in r['differences']:
        x,y=d['old'],d['new']
        if norm(x['asm'])!=norm(y['asm']):
            assert x['pc'] in allowed_asm,(name,d)
            if x['pc']==0x10:
                assert x['asm']=='IADD3 R1, PT, PT, R1, -0x58, RZ' and y['asm']=='IADD3 R1, PT, PT, R1, -0x18, RZ'
            else:
                oldaddr=int(x['asm'].split()[-1],16);newaddr=int(y['asm'].split()[-1],16)
                assert oldaddr-newaddr==240 and x['asm'].startswith('MOV R2, ')
        if x['hi']!=y['hi']:
            assert (x['hi']^y['hi']) & ((1<<41)-1)==0,'An operand encoding changed, not only instruction control fields'
            assert b[y['pc']//16]==y
            struct.pack_into('<Q',newcode,y['pc']+8,x['hi'])
            changes.append(dict(region=name,old_pc=hex(x['pc']),new_pc=hex(y['pc']),
                                asm=y['asm'],before_hi=y['hi'],after_hi=x['hi'],xor=y['hi']^x['hi']))
assert len(changes)==103
binary=Path(build[1]['binary']);raw=binary.read_bytes();assert sha(raw)==build[1]['binary_sha256']
assert raw.count(oldcode)==1;offset=raw.index(oldcode)
out=binary.with_name('loader_register_r48_sched32');assert not out.exists()
modified=raw[:offset]+newcode+raw[offset+len(oldcode):];out.write_bytes(modified);out.chmod(0o755)
assert len(raw)==len(modified) and raw[:offset]==modified[:offset] and raw[offset+len(oldcode):]==modified[offset+len(oldcode):]
sass=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(out)],text=True)
blocks=re.split(r'(?=\t\tFunction :)',sass)
selected=[s for s in blocks if s.splitlines() and s.splitlines()[0].strip()=='Function : '+build[1]['residual_symbol']]
assert len(selected)==1
dest=P/'loader_register_r48_sched32.residual.sass';dest.write_text(selected[0])
assert encode(parse(dest))==newcode
result=dict(status='Experimental diagnostic schedule control prepared; no GPU execution yet',
            binary=str(out),binary_sha256=sha(modified),parent_binary_sha256=sha(raw),
            residual_sass_sha256=sha(dest.read_bytes()),changed_control_words=len(changes),changes=changes,
            static_gate=True,baseline_rebuilt_native_exact=True,
            unchanged='All bytes outside 103 control fields in the native ResidualMask function match compiled r48',
            remaining_differences_from_r32=['Load register allocation/scheduling/spill removal',
                'Common stack allocation 88 -> 24 bytes','Code address relocation/layout',
                'Other specialized kernels remain compiler-generated r48; schedule control applies only to ResidualMask'],
            limitations=['Diagnostic binary only, never deploy without separate production validation.',
                'Restoring instruction controls can affect cross-region dependency handling; golden and repeated tests mandatory before timing.',
                'No claim of pure spill latency or hardware theoretical cycles from this comparison.'])
(P/'loader_register_schedule_control.json').write_text(json.dumps(result,indent=2)+'\n')
print('PREPARED_CONTROL',len(changes),str(out),sha(modified))
