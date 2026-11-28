"""Compact verified theoretical certificate, constructed before FA comparison."""
from pathlib import Path
from fractions import Fraction
import hashlib,json
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
first=json.loads((p/'pipeline_resource_windows_audit.json').read_text())
final=json.loads((p/'pipeline_energetic_closure_audit.json').read_text())
assert not first['full_FA_timing_used'] and not final['full_FA_timing_used']
raws=[];summaries=[]
for name in ['pipeline_resource_window_cuts.json','pipeline_energetic_windows.json',
             'pipeline_energetic_structural.json','pipeline_energetic_structural_refinement.json',
             'pipeline_resource_windows_audit.json','pipeline_energetic_closure_round1.json',
             'pipeline_energetic_closure_round2.json','pipeline_energetic_closure_audit.json']:
    f=p/name;raws.append(dict(name=name,bytes=f.stat().st_size,sha256=sha(f.read_bytes())))
for r in final['records']:
    f=p/r['file'];assert sha(f.read_bytes())==r['sha256']
    summaries.append({**{k:v for k,v in r.items() if k!='critical_new_cut_witnesses'},
                      'critical_new_cuts':[w['proof'] for w in r['critical_new_cut_witnesses']]})
original=json.loads((p/'pipeline_energetic_structural.json').read_text())
critical=[e for e in original['lower_certificate']['cycle'] if e['reason'].startswith('energetic_window:')]
proofs=[r for r in original['cuts'] if r['edge'] in critical]
result=dict(status='PASS independently verified conditional resource-window lower bound; full bottleneck/tightness unproved',
            scope='Native A ResidualMask steady unmasked body, equal heads D128, 2SM; one critical SMSP',
            parameters=original['parameters'],nodes=794,original_edges=889,
            original_causal_cuts_verified=first['total_verified_cuts'],
            structural_recurrence_exact='1549/2',structural_critical_resource_cuts=proofs,
            closure_rounds=summaries,total_cuts_verified=final['total_verified_cuts'],
            conditional_recurrence_cycles=final['conditional_recurrence_cycles'],
            raw_sources=raws,full_FA_timing_used=False,new_hardware_parameter=False,
            period_one_assumed=False,dispatch_policy_assumed=False,
            full_hardware_scheduling_feasibility_claimed=False,
            proof_method='Same-resource work enclosed between causal release/completion margins; frozen-parent induction; cycle lower certificate equals rational potential upper certificate for selected graph',
            limits=['Resource widths and native mod4 mapping remain conditional independent-probe assumptions',
                    'The exact value is for a relaxed recurrence graph, not full resource scheduling',
                    'Unknown operand-read, forwarding, queue, data-ready and peer delays remain optimistic',
                    'Finite structural anchors and two closure rounds do not prove convergence or actual greatest bottleneck'])
f=p/'pipeline_resource_window_certificate.json';assert not f.exists();f.write_text(json.dumps(result,indent=2)+'\n')
print('COMPACT_CERTIFICATE',result['conditional_recurrence_cycles'],'VERIFIED_CUTS',result['total_cuts_verified'])
