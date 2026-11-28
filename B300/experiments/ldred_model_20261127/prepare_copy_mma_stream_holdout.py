"""Change only host length choices; require identical native device code."""
from pathlib import Path
import json,hashlib,subprocess,re
p=Path(__file__).resolve().parent
s=(p/'copy_mma_stream.cu').read_text();old='std::vector<int>{1,2,4,8,16}'
assert s.count(old)==1
f=p/'copy_mma_stream_holdout.cu';f.write_text(s.replace(old,'std::vector<int>{3,6,12}'))
cmd=json.loads((p/'copy_mma_stream_build_command.json').read_text())
cmd=[str(f) if x==str(p/'copy_mma_stream.cu') else str(p/'copy_mma_stream_holdout') if x==str(p/'copy_mma_stream') else x for x in cmd]
(p/'copy_mma_stream_holdout_build_command.json').write_text(json.dumps(cmd,indent=2))
r=subprocess.run(cmd,capture_output=True,text=True)
(p/'copy_mma_stream_holdout_build.log').write_text(r.stdout+r.stderr);assert r.returncode==0,r.stderr
sass=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-sass',str(p/'copy_mma_stream_holdout')],text=True)
(p/'copy_mma_stream_holdout.sass').write_text(sass)
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda s:[(m[1],m[2].strip(),m[3],m[4]) for m in re.finditer(pat,s)]
assert parse(sass)==parse((p/'copy_mma_stream.sass').read_text())
assert sass.count('Function :')==1
r=dict(status='STATIC PASS; identical native kernel, only host test lengths changed',
       executable_sha256=hashlib.sha256((p/'copy_mma_stream_holdout').read_bytes()).hexdigest(),
       source_sha256=hashlib.sha256(f.read_bytes()).hexdigest(),native_instructions_identical=True,
       reference_executable_sha256=hashlib.sha256((p/'copy_mma_stream').read_bytes()).hexdigest(),
       heldout_lengths=[3,6,12])
(p/'copy_mma_stream_holdout_audit.json').write_text(json.dumps(r,indent=2))
print('COPY_MMA_STREAM_HOLDOUT_STATIC_PASS')
