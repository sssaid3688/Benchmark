"""Native FA diagnostic: clear only steady-softmax FFMA2 source-reuse flags."""
from pathlib import Path
import hashlib, json, re, struct, subprocess

p = Path(__file__).resolve().parent
exe = Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8/b300_fa_ldred32')
dump = '/usr/local/cuda-13.0/bin/cuobjdump'
sha = lambda b: hashlib.sha256(b).hexdigest()
raw = exe.read_bytes()
old = json.loads((p/'binary_audit.json').read_text())['ldred32']
assert sha(raw) == old['sha256']
pat = r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def parse(s):
    return [dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
def sections(s):
    return {v.splitlines()[0].strip():parse(v) for v in s.split('Function :')[1:]}
def enc(xs):
    return b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in xs)
base_sass = subprocess.check_output([dump,'--dump-sass',str(exe)],text=True)
base_sections = sections(base_sass)
name = old['function']; xs=base_sections[name]
assert xs == parse((p/'ldred32.sass').read_text()) and len(xs)==4936
ys=[dict(x) for x in xs]; changes=[]
for x in xs:
    if not (0x9b00 <= x['pc'] < 0xae80 and x['asm'].startswith('FFMA2') and '.reuse' in x['asm']): continue
    flags=(x['hi']>>58)&15
    assert flags in (2,4) and (x['hi']>>45)&1 == 1
    y=ys[x['pc']//16]; y['hi'] &= ~(flags<<58); y['asm']=x['asm'].replace('.reuse','')
    changes.append(dict(pc=hex(x['pc']),before=x['asm'],after=y['asm'],xor_high=hex(x['hi']^y['hi'])))
assert len(changes)==27 and raw.count(enc(xs))==1
modified=raw.replace(enc(xs),enc(ys))
assert sum(a!=b for a,b in zip(raw,modified))==27 and len(modified)==len(raw)
manifest=p/'native_reuse_static_audit.json'; assert not manifest.exists()
records=[]
for arm,data in [('original',raw),('softmax_fma_reuse_off',modified)]:
    dst=p/f'native_reuse_{arm}'; assert not dst.exists(); dst.write_bytes(data); dst.chmod(0o755)
    sass=subprocess.check_output([dump,'--dump-sass',str(dst)],text=True)
    expected=dict(base_sections); expected[name]=xs if arm=='original' else ys
    assert sections(sass)==expected
    assert subprocess.check_output([dump,'--dump-resource-usage',str(dst)],text=True)==subprocess.check_output([dump,'--dump-resource-usage',str(exe)],text=True)
    assert subprocess.check_output([dump,'--dump-ptx',str(dst)])==subprocess.check_output([dump,'--dump-ptx',str(exe)])
    (p/f'native_reuse_{arm}.sass').write_text('\n'.join(sass.splitlines())+'\n')
    records.append(dict(arm=arm,filename=dst.name,sha256=sha(data)))
result=dict(status='STATIC PASS; runtime golden pending',baseline_sha256=sha(raw),function=name,
    modified_range='ResidualMask steady softmax PCs 0x9b00 <= PC < 0xae80',
    changes=changes,changed_bits=27,changed_bytes=27,all_other_file_bytes_identical=True,
    all_other_functions_identical=True,all_resources_and_PTX_identical=True,variants=records,
    runtime_environment={'CUDA_DISABLE_PTX_JIT':'1','CUDA_FORCE_PTX_JIT':'unset'},
    plan=dict(golden_shapes=[129,8193,8193],h=16,d=128,performance_shape=170100,
              order=['original','softmax_fma_reuse_off','softmax_fma_reuse_off','original'],
              warmups=10,samples=10,timing=['NSYS kernel only','ordinary NCU hardware metrics base-clock diagnostic']),
    prospective_interpretation=[
      'This directly tests whether existing steady-softmax FFMA2 reuse hints matter to native FA.',
      'A small native effect limits transferring the large isolated CVT/FMA yield/reuse gap; it does not rule out RF contention.',
      'A material effect motivates independent operand-read calibration; no elapsed native cycles become theory inputs.',
      'This is not a yield ablation, not a removal of every reuse hint, and not a general register-file bandwidth measurement.',
      'Unchanged arithmetic should preserve O/LSE output digests; golden is mandatory before timing.'])
manifest.write_text(json.dumps(result,indent=2)+'\n')
print('NATIVE_REUSE_STATIC_PASS_27_BITS',flush=True)
