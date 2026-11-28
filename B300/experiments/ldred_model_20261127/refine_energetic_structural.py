"""Test the proven rational cycle ratio exactly using integer-scaled weights."""
from pathlib import Path
from fractions import Fraction
from dataclasses import asdict
import hashlib,json,time
from pipeline_cycle_bound import Edge,build
from pipeline_energetic_windows import period_check
p=Path(__file__).resolve().parent;t0=time.monotonic()
source=p/'pipeline_energetic_structural.json';d=json.loads(source.read_text())
nodes,edges=build(d['parameters']);cuts=[Edge(**r['edge']) for r in d['cuts']];combined=edges+cuts
ratio=Fraction(d['proven_cycle_lower_bound_exact']);scale=ratio.denominator
scaled=[Edge(e.src,e.dst,e.lag,e.cycles*scale,e.reason) for e in combined]
check=period_check(nodes,scaled,ratio.numerator)
if check['feasible_potential']:
    pot=check['potential']
    assert all(pot[e.dst]+ratio.numerator*e.lag>=pot[e.src]+scale*e.cycles for e in combined)
out=dict(status='EXACT recurrence certified by equal rational lower cycle and upper potential' if check['feasible_potential'] else 'Rational lower cycle is not yet the maximum',
         source=dict(name=source.name,sha256=hashlib.sha256(source.read_bytes()).hexdigest()),
         recurrence_lower_exact=str(ratio),exact=check['feasible_potential'],weight_scale=scale,
         scaled_check=check,full_FA_timing_used=False,dispatch_policy_assumed=False,
         full_hardware_scheduling_feasibility_claimed=False,wall_seconds=time.monotonic()-t0)
f=p/'pipeline_energetic_structural_refinement.json';assert not f.exists();f.write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps({k:v for k,v in out.items() if k!='scaled_check'},indent=2),flush=True)
