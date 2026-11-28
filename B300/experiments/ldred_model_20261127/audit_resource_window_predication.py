"""Ensure new resource cuts do not charge predicated execution work."""
from pathlib import Path
from collections import Counter
import hashlib,json
from pipeline_cycle_bound import build
from pipeline_modulo_solver import reservations
p=Path(__file__).resolve().parent
nodes,edges=build(json.loads((p/'pipeline_cycle_ex2_result.json').read_text())['parameters'])
packed=[(n,v) for n,v in nodes.items() if ('packed_max_shared',2) in reservations(v['asm'],True)]
assert packed and all(not v['asm'].startswith('@') for n,v in packed)
rows=[]
for name in ['pipeline_resource_window_cuts.json','pipeline_energetic_windows.json','pipeline_energetic_structural.json',
             'pipeline_energetic_closure_round1.json','pipeline_energetic_closure_round2.json']:
    f=p/name;d=json.loads(f.read_text());counts=Counter(r['resource'] for r in d['cuts'])
    assert set(counts)<={'issue','packed_max_shared'}
    rows.append(dict(file=name,sha256=hashlib.sha256(f.read_bytes()).hexdigest(),resources=dict(counts)))
out=dict(status='PASS every winning cut uses issue or unconditional packed/max work only',
         files=rows,unconditional_packed_max_nodes=len(packed),
         no_predicated_execution_resource_work_in_new_cuts=True,
         remaining_assumption='Predicated instructions still consume issue slots; original dependency/latency assumptions are inherited',
         full_FA_timing_used=False)
f=p/'resource_window_predication_audit.json';assert not f.exists();f.write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps(out,indent=2))
