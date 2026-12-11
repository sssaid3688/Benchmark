"""Apply only the audited QK0 wait-placement change to complete native FA."""
import ast
import hashlib
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent
base=P/'lp_mma_wait_cpu_v1/prepare.py';s=base.read_text()
replacements=[
 ("P/'lp_stats_wait_cpu_v1/overlay_v1/control/lp_fa4'","P/'lp_sw32_overlay_v1/hw32/lp_fa4'"),
 ('ae110a446d3d14451d3d1d483cde2ace4242017332112bd7a29e479c4956e71d','13a0d60b47a5a21743f3a536d9cfb9d4c5afa01ac7b99cb0b65efce9822565ed'),
 ('CPU_ISOLATED_MMA_WAIT_SOURCE_READY','CPU_ISOLATED_NATIVE_WAIT_SOURCE_READY'),
 ('correct_FA_claim=False','correct_FA_math_preserved=True')]
for a,b in replacements:assert a in s;s=s.replace(a,b)
ast.parse(s);assert not (H/'prepare.py').exists();(H/'prepare.py').write_text(s)
print('Created complete-FA preparation script',hashlib.sha256(s.encode()).hexdigest())
