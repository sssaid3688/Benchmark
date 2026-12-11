"""Create serial full-FA captures, gated by fresh accuracy and static evidence."""
import ast
import hashlib
from pathlib import Path
import shutil
H=Path(__file__).resolve().parent;P=H.parent
s=(P/'lp_mma_wait_cpu_v1/run_suite.py').read_text()
for a,b in [('7dfc2ff30d8cfa03cd69be763a249f28fd2dcd459b61a6446157bfd3d9a4d4f7','1e03318654454c4d3d86325c353bd163b6e5ed52653814fa2e82037b2c670ee3'),('PASS_MMA_WAIT','PASS_NATIVE_WAIT')]:
    assert a in s;s=s.replace(a,b)
ast.parse(s);assert not (H/'run_suite.py').exists();(H/'run_suite.py').write_text(s)
shutil.copyfile(P/'lp_mma_wait_cpu_v1/review_observation.py',H/'review_observation.py')
print(hashlib.sha256(s.encode()).hexdigest())
