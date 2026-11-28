"""Audit counter attribution and same-value C-source operand controls."""
from pathlib import Path
import hashlib,json
from collections import Counter
from pipeline_cycle_bound import build
p=Path(__file__).resolve().parent
read=lambda name:json.loads((p/name).read_text())
onoff=read('fp8_conversion_counter_hardware.json');nop=read('fp8_conversion_nop_hardware.json')
attribution=[]
for n in [16,64]:
    off=next(r for r in onoff['records'] if r['iterations']==n and not r['enabled'])
    on=next(r for r in onoff['records'] if r['iterations']==n and r['enabled'])
    blank=next(r for r in nop['records'] if r['iterations']==n)
    assert on['counters']==off['counters'],'Do not silently assume predicates suppress pipe counting'
    assert blank['golden']==off['golden']
    delta={k:off['counters'][k]-blank['counters'][k] for k in off['counters']}
    assert delta.pop('smsp__inst_executed_pipe_alu.sum')==4*n*128
    assert all(v==0 for v in delta.values())
    attribution.append(dict(iterations=n,delta_ALU_warp_instructions=4*n*128,
        all_other_selected_counters_identical=True,predicate_off_still_counted=True))
dynamic=[]
for family in ['fp8_overlap','fp8_overlap_normal']:
    data=read(family+'_hardware.json');a,b=data['records'];assert [a['iterations'],b['iterations']]==[128,512]
    delta=b['counters']['smsp__inst_executed_pipe_alu.sum']-a['counters']['smsp__inst_executed_pipe_alu.sum']
    assert delta==4*(512-128)*128
    instruction_delta=b['counters']['smsp__inst_executed.sum']-a['counters']['smsp__inst_executed.sum']
    uniform_delta=b['counters']['smsp__inst_executed_pipe_uniform.sum']-a['counters']['smsp__inst_executed_pipe_uniform.sum']
    assert instruction_delta==4*384*259 and uniform_delta==4*384*2
    assert a['counters']['smsp__inst_executed_pipe_alu.avg.peak_sustained']==b['counters']['smsp__inst_executed_pipe_alu.avg.peak_sustained']==0.5
    dynamic.append(dict(family=family,delta_alu=delta,expected=196608,
        delta_all_instructions=instruction_delta,delta_uniform=uniform_delta,
        alu_peak_warp_instructions_per_smsp_cycle=0.5,
        extrapolated_service_lower_constraint_per_CVT_warp_instruction=2,
        note='A throughput capacity constraint, not dependency latency or a fixed per-instruction runtime'))
files=['fp8_overlap_try0.results.json','fp8_overlap_normal_try0.results.json',
       'fp8_overlap_c_register_try0.results.json','fp8_overlap_try1.results.json']
data=[read(f) for f in files]
assert all(len(d['rows'])==54 and d['launches']==1080 and d['warmups_per_config']==10 and d['samples_per_config']==10 for d in data)
assert data[0]['driver_sha256']==data[2]['driver_sha256']==data[3]['driver_sha256']
assert data[0]['cubin_sha256']==data[3]['cubin_sha256']
assert data[1]['cubin_sha256']==data[2]['cubin_sha256']
hash_checks={
    'fp8_conversion_counter_predicated':read('fp8_conversion_counter_static_audit.json')['predicated_sha256'],
    'fp8_conversion_counter_nop':read('fp8_conversion_counter_nop_audit.json')['nop_sha256'],
    'fp8_overlap_pure.cubin':data[0]['cubin_sha256'],
    'fp8_overlap_normal_pure.cubin':data[1]['cubin_sha256'],
    'fp8_overlap_probe_driver':data[0]['driver_sha256'],
    'fp8_overlap_normal_driver':data[1]['driver_sha256']}
for name,want in hash_checks.items():assert hashlib.sha256((p/name).read_bytes()).hexdigest()==want,name
causal=read('fp8_overlap_c_operand_audit.json')
assert len(causal['changes'])==384 and causal['resource_usage_identical']
summary=[]
for idx,label in enumerate(['RZ_before','register_normal_values','register_same_values','RZ_after']):
    for other in [0,1,2]:
        item=dict(arm=label,other=other,source=files[idx])
        for mask,key in [(1,'conversion_alone'),(2,'other_alone'),(3,'together')]:
            values=[r['cycles_per_loop'] for r in data[idx]['fits'] if r['other']==other and r['mask']==mask]
            assert len(values)==2;item[key]=[min(values),max(values)]
        summary.append(item)
rz=[r['cycles_per_loop'] for d in [data[0],data[3]] for r in d['fits'] if r['other']==1 and r['mask']==3]
reg=[r['cycles_per_loop'] for r in data[2]['fits'] if r['other']==1 and r['mask']==3]
effect=dict(rz_range=[min(rz),max(rz)],register_same_values_range=[min(reg),max(reg)],
    extra_cycles_per_probe_loop_range=[min(reg)-max(rz),max(reg)-min(rz)],
    slowdown_fraction_range=[min(reg)/max(rz)-1,max(reg)/min(rz)-1],
    accepted_per_instruction_delay=False,
    explanation='Same driver/inputs/outputs, only F2FP C operand source bytes differ; A/B/A envelope persists')
nodes,_=build(read('pipeline_cycle_ex2_result.json')['parameters']);native=[]
for name,v in nodes.items():
    if v['asm'].startswith('F2FP.'):
        args=[s.strip().split('.')[0] for s in v['asm'].split(None,1)[1].split(',')]
        native.append(dict(node=name,src_a=args[1],src_b=args[2],src_c=args[3],
            C_register=args[3]!='RZ',C_distinct=args[3]!='RZ' and args[3] not in (args[1],args[2])))
assert len(native)==64 and sum(r['C_register'] for r in native)==32 and sum(r['C_distinct'] for r in native)==32
prefixes=[]
for pattern in ['fp8_conversion_*try*.telemetry.jsonl','fp8_overlap*try*.telemetry.jsonl','ncu_fp8*try*.telemetry.jsonl']:
    for f in p.glob(pattern):
        rows=[json.loads(s) for s in f.read_text().splitlines()]
        assert rows and all(not r['foreign'] for r in rows),f.name
        prefixes.append(f.name)
result=dict(status='PASS counters, numerical controls, source-only A/B/A effect; physical contention model still unproved',
    counter_attribution=attribution,loop_count_audits=dynamic,overlap_summary=summary,current_artifact_hashes=hash_checks,
    C_source_effect=effect,native_C_sources=native,
    performance_configs=216,performance_launches_including_warmup=4320,
    timing_samples_per_config=10,raw_timing_distribution='Only per-config min/median and group minima printed by this probe; individual 10 samples not exported',
    telemetry_files_checked=sorted(set(prefixes)),full_fa_timing_used=False,
    model_change='No universal C-source penalty/shared-pipe reservation accepted; current full-FA bound remains786',
    limits=['ALU pipeline attribution does not identify register-bank or operand-collector hardware',
        'Normal-vs-tiny initial comparison changes both C operand and values; same-value C operand control is the causal test',
        'Probe C register aliases B source; all 32 nonzero native C operands are distinct from A/B',
        '128 NOP sites and loop/clock overhead remain in probe; its measured slope is not a FA per-tile parameter'])
(p/'fp8_resource_audit.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(dict(status=result['status'],counter_attribution=attribution,C_source_effect=effect,native_register_C_count=32),indent=2))
