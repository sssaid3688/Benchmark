"""Adopt independently checked address results after preserving prior state."""
from pathlib import Path
import hashlib,json,subprocess,sys,zipfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
assert json.loads((p/'ready_address_local_verification.json').read_text())['all_raw_bytes_verified']
validation=json.loads((p/'ready_address38_validation.json').read_text())
assert validation['conditional_address38_supported'] and not validation['full_FA_timing_used']
closure=json.loads((p/'pipeline_address_ready_closure_summary.json').read_text())
audit=json.loads((p/'pipeline_address_ready_fixed_point_audit.json').read_text())
assert closure['selected_operator_fixed_point'] and audit['selected_operator_fixed_point']
assert audit['maximum_excess_cycles']==0 and audit['conditional_recurrence_exact']==closure['selected_graph_exact']
observations=['ablation_summary.json','performance.json','fixed_clock_summary.json']
hashes={n:sha((p/n).read_bytes()) for n in observations}
prior=['ceiling_comparison.py','ceiling_comparison_uniform_ready.py','ceiling_comparison.json',
       'THEORETICAL_CEILING.md','CONTINUATION.md','READY_SINGLE_CHECK_NEXT.md']
proofs=['ready_address38_validation.json','pipeline_address_ready_closure_summary.json','pipeline_address_ready_fixed_point_audit.json',
        'ready_address_graph.py','extend_address_ready_closure.py','audit_address_ready_fixed_point.py','integrate_address_ready.py']
proofs += [r['file'] for r in closure['records']]
items={n:(p/n).read_bytes() for n in prior+proofs}
dest=p/'address_ready_model_raw.zip';assert not dest.exists()
with zipfile.ZipFile(dest,'x',compression=zipfile.ZIP_DEFLATED) as z:
    for n,b in items.items():z.writestr(n,b)
with zipfile.ZipFile(dest) as z:
    assert set(z.namelist())==set(items)
    for n,b in items.items():assert z.read(n)==b
manifest=dict(status='PASS prior state and exact new proofs preserved',archive=dest.name,bytes=dest.stat().st_size,
              sha256=sha(dest.read_bytes()),files={n:sha(b) for n,b in items.items()},all_entries_verified=True)
(p/'address_ready_model_raw_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8',newline='\n')
code=(p/'ceiling_comparison_uniform_ready.py').read_text()
insertion="""address=json.loads((p/'pipeline_address_ready_closure_summary.json').read_text())
address_audit=json.loads((p/'pipeline_address_ready_fixed_point_audit.json').read_text())
address_probe=json.loads((p/'ready_address38_validation.json').read_text())
assert address_probe['conditional_address38_supported'] and not address_probe['full_FA_timing_used']
assert address['selected_operator_fixed_point'] and address_audit['selected_operator_fixed_point']
assert address_audit['maximum_excess_cycles']==0
assert address_audit['conditional_recurrence_exact']==address['selected_graph_exact']
assert address_audit['metadata']==address['base_graph']
for n,h in address_probe['source_sha256'].items():assert sha((p/n).read_bytes())==h
for n,h in address['base_graph']['source_sha256'].items():assert sha((p/n).read_bytes())==h
for r in address['records']:assert sha((p/r['file']).read_bytes())==r['sha256']
assert address_audit['source']==dict(name=address['records'][-1]['file'],sha256=address['records'][-1]['sha256'])
"""
assert code.count('flops_per_sm_tile=4*128**3;')==1
code=code.replace('flops_per_sm_tile=4*128**3;',insertion+'flops_per_sm_tile=4*128**3;')
code=code.replace("period=max(uniform['certificate']['cycles'],", "period=max(address['selected_graph_cycles'],")
code=code.replace("assert period==uniform['combined_bound_cycles']", "assert period>=uniform['combined_bound_cycles']")
code=code.replace('independently calibrated uniform checks','independently calibrated address classes')
code=code.replace("vector_or_mixed=0)","vector_or_mixed=38)")
code=code.replace('Uniform ready-result calibrated under independent probe conditions; vector/mixed unknown and relaxed to0',
                  'Uniform36 and vector/mixed38 conditionally calibrated; native mixed-load transfer remains an assumption')
code=code.replace("unknown_nodes=uniform['unknown_vector_nodes']", "nodes_requiring_vector_probe=uniform['unknown_vector_nodes']")
code=code.replace('current_graph_resource_closure_fixed_point=False,', """current_graph_resource_closure_fixed_point=True,
    address_ready_calibration=dict(uniform=36,vector_mixed=38,launches=address_probe['total_launches'],
        prospective_formal_configurations=address_probe['prospective_formal_configurations'],
        original36_address_transfer_passed=False,scope=address_probe['limitations']),
    address_ready_graph_exact=address['selected_graph_exact'],address_ready_graph_cycles=address['selected_graph_cycles'],
    address_ready_closure_rounds=len(address['records']),
    address_ready_fixed_point_audit=dict(windows=address_audit['windows_verified'],maximum_excess_cycles=address_audit['maximum_excess_cycles']),""")
code=code.replace('TMA completion,vector-address check latency and late-producer waits', 'TMA completion and late-producer waits')
code=code.replace('Uniform36 transfer to mixed native load and the NCU base-clock regime', 'Ready-result transfer to mixed native load and the NCU base-clock regime')
code=code.replace('Ready0 closure was fixed; fresh closure of the stronger uniform-ready graph has not been computed.',
                  'Address-ready closure is fixed only for131 anchors/three layers of the selected resource-window operator.')
needle="'pipeline_uniform_ready_extension.json','ready_result_summary.json','native_ready_spacing_audit.json']})"
assert needle in code
code=code.replace(needle,"'pipeline_uniform_ready_extension.json','ready_result_summary.json','native_ready_spacing_audit.json',\n                       'pipeline_address_ready_closure_summary.json','pipeline_address_ready_fixed_point_audit.json','ready_address38_validation.json']})")
code=code.replace('independent_recurrence_parameters=', 'base_ready_zero_recurrence_parameters=')
code=code.replace('prospective38_cycle_model_accepted=', 'historical_unroll38_model_accepted=')
code=code.replace('uniform_ready_graph_exact=', 'historical_uniform_only_graph_exact=')
code=code.replace('uniform_ready_graph_cycles=', 'historical_uniform_only_graph_cycles=')
(p/'ceiling_comparison_address_ready.py').write_text(code,encoding='utf-8',newline='\n')
(p/'ceiling_comparison.py').write_text("from pathlib import Path\nimport runpy\nrunpy.run_path(str(Path(__file__).resolve().parent/'ceiling_comparison_address_ready.py'),run_name='__main__')\n",encoding='utf-8',newline='\n')
subprocess.run([sys.executable,str(p/'ceiling_comparison.py')],check=True,capture_output=True,text=True)
assert hashes=={n:sha((p/n).read_bytes()) for n in observations}
model=json.loads((p/'ceiling_comparison.json').read_text())['model']
result=dict(status='PASS scoped adoption; actual maximum bottleneck still unproved',uniform=36,vector_mixed=38,
            native_nodes_by_address_class=[5,6],current_graph_exact=closure['selected_graph_exact'],
            combined_bound_cycles=model['conditional_combined_bound_cycles'],original_performance_sources_unchanged=hashes,
            prior_current_preserved_in=manifest['archive'],full_FA_timing_used=False,full_hardware_bottleneck_proven=False)
(p/'address_ready_integration.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps(result,indent=2))
