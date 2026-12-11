"""Create serial formal suite after an explicit static review."""
import ast
import hashlib
from pathlib import Path
import shutil
H=Path(__file__).resolve().parent;P=H.parent
s=(P/'lp_score_drain_cpu_v1/run_suite.py').read_text()
for a,b in [('71332f8868472f1697563a992ca3e8b8f5181d5728d36b1770e91661cc6eea6b','7dfc2ff30d8cfa03cd69be763a249f28fd2dcd459b61a6446157bfd3d9a4d4f7'),('skip_steady_drain','defer_qk0_wait'),('PASS_SCORE_DRAIN','PASS_MMA_WAIT')]:
 assert a in s;s=s.replace(a,b)
ast.parse(s);assert not (H/'run_suite.py').exists();(H/'run_suite.py').write_text(s)
shutil.copyfile(P/'lp_score_drain_cpu_v1/review_observation.py',H/'review_observation.py')
print(hashlib.sha256(s.encode()).hexdigest())
