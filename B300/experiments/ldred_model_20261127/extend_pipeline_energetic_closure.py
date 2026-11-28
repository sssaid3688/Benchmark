"""Continue frozen-parent proofs to a fixed point, at most four new rounds."""
from pathlib import Path
from fractions import Fraction
from dataclasses import asdict
import hashlib,json,time
from pipeline_cycle_bound import Edge,build
from pipeline_energetic_windows import period_check
from pipeline_energetic_closure import derive_round

def deduplicate(edges):
    strongest={}
    for e in edges:
        k=e.src,e.dst,e.lag
        if k not in strongest or e.cycles>strongest[k].cycles:strongest[k]=e
    return list(strongest.values())

def certify(nodes,edges,previous_cycle):
    by_key={(e.src,e.dst,e.lag):e for e in deduplicate(edges)}
    cycle=[by_key[e['src'],e['dst'],e['lag']] for e in previous_cycle]
    ratio=Fraction(sum(e.cycles for e in cycle),sum(e.lag for e in cycle));checks=[]
    for attempt in range(100):
        scale=ratio.denominator
        check=period_check(nodes,[Edge(e.src,e.dst,e.lag,e.cycles*scale,e.reason) for e in edges],ratio.numerator)
        checks.append(dict(period=str(ratio),feasible_potential=check['feasible_potential']))
        if check['feasible_potential']:
            return dict(exact=str(ratio),cycles=float(ratio),weight_scale=scale,
                        lower_cycle=[asdict(e) for e in cycle],potential_scaled=check['potential'],checks=checks)
        assert all(e['cycles']%scale==0 for e in check['cycle'])
        cycle=[Edge(**dict(e,cycles=e['cycles']//scale)) for e in check['cycle']]
        new=Fraction(sum(e.cycles for e in cycle),sum(e.lag for e in cycle));assert new>ratio;ratio=new
    raise AssertionError('Bounded exact cycle search did not finish')

def run():
    p=Path(__file__).resolve().parent;t0=time.monotonic();sha=lambda b:hashlib.sha256(b).hexdigest()
    old=json.loads((p/'pipeline_resource_window_certificate.json').read_text())
    expected={r['name']:r['sha256'] for r in old['raw_sources']}
    inputs=['pipeline_energetic_structural.json','pipeline_energetic_closure_round1.json','pipeline_energetic_closure_round2.json']
    ds=[];parents=[]
    for name in inputs:
        f=p/name;assert sha(f.read_bytes())==expected[name];ds.append(json.loads(f.read_text()))
        parents.append(dict(name=name,sha256=sha(f.read_bytes())))
    d=ds[0];nodes,edges=build(d['parameters'])
    for x in ds:edges+= [Edge(**r['edge']) for r in x['cuts']]
    edges=deduplicate(edges);previous_cycle=ds[-1]['certificate']['lower_cycle'];records=[]
    for round_i in range(3,7):
        f=p/f'pipeline_energetic_closure_round{round_i}.json';assert not f.exists()
        cuts,proofs,windows=derive_round(nodes,edges,d['anchors']);combined=edges+cuts
        certificate=certify(nodes,combined,previous_cycle)
        result=dict(status='CONDITIONAL frozen-parent resource closure; actual hardware tightness unproved',
                    round=round_i,parents=list(parents),parameters=d['parameters'],anchors=d['anchors'],layers=3,
                    input_edges=len(edges),new_cuts=len(cuts),windows_considered=windows,cuts=proofs,
                    certificate=certificate,full_FA_timing_used=False,dispatch_policy_assumed=False,
                    period_one_assumed=False,all_memberships_use_frozen_previous_graph=True,
                    selected_window_operator_fixed_point=(not cuts),wall_seconds=time.monotonic()-t0)
        f.write_text(json.dumps(result,indent=2)+'\n')
        parents.append(dict(name=f.name,sha256=sha(f.read_bytes())))
        records.append(dict(file=f.name,sha256=sha(f.read_bytes()),new_cuts=len(cuts),recurrence_exact=certificate['exact']))
        print('CLOSURE_EXTENSION_COMPLETE',round_i,'EXACT',certificate['exact'],'CUTS',len(cuts),flush=True)
        edges=deduplicate(combined);previous_cycle=certificate['lower_cycle']
        if not cuts:break
    summary=dict(status='FIXED POINT for selected anchors/three-layer resource-window operator' if not cuts else 'Four-round extension complete; fixed point not proved',
                 records=records,selected_window_operator_fixed_point=(not cuts),
                 conditional_recurrence_cycles=certificate['cycles'],conditional_recurrence_exact=certificate['exact'],
                 full_FA_timing_used=False,full_bottleneck_complete=False)
    f=p/'pipeline_closure_extension_summary.json';assert not f.exists();f.write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary,indent=2),flush=True)

if __name__=='__main__':run()
