"""Disable only the two CP predicates, to check that copied values are live."""
from pathlib import Path
import re,json,struct,hashlib,subprocess
p=Path(__file__).resolve().parent
raw=(p/'copy_mma_stream').read_bytes();s=(p/'copy_mma_stream.sass').read_text()
audit=json.loads((p/'copy_mma_stream_static_audit.json').read_text())
assert hashlib.sha256(raw).hexdigest()==audit['executable_sha256']
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
xs=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,s)]
ys=[];changes=[]
for x in xs:
    y=dict(x)
    if 'UTCCP' in x['asm']:
        assert x['asm'].startswith('@UP2 ')
        y['lo']=(y['lo']&~(15<<12))|(15<<12)
        y['asm']=x['asm'].replace('@UP2 ','@!UPT ',1)
        changes.append(hex(x['pc']))
    ys.append(y)
assert changes==['0x4d00','0x5000']
enc=lambda a:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in a)
old=enc(xs);assert raw.count(old)==1
out=raw.replace(old,enc(ys));f=p/'copy_mma_stream_negative';f.write_bytes(out);f.chmod(0o755)
assert len(out)==len(raw) and sum(a!=b for a,b in zip(raw,out))==2
sass=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-sass',str(f)],text=True)
(p/'copy_mma_stream_negative.sass').write_text(sass)
actual=[(int(m[1],16),m[2].strip(),int(m[3],16),int(m[4],16)) for m in re.finditer(pat,sass)]
assert actual==[(x['pc'],x['asm'],x['lo'],x['hi']) for x in ys]
(p/'copy_mma_stream_negative_audit.json').write_text(json.dumps(dict(status='STATIC PASS; negative golden test required',
    original_sha256=hashlib.sha256(raw).hexdigest(),negative_sha256=hashlib.sha256(out).hexdigest(),
    changed_pcs=changes,changed_bytes=2,only_predicate_bits_changed=True,
    expected_test='mode2 tiles1 rounds4: COPY check rejects and first accumulator differs from768'),indent=2))
print('COPY_MMA_NEGATIVE_STATIC_PASS')
