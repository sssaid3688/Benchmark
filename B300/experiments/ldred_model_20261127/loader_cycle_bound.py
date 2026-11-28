"""Native loader intrinsic recurrence, with uncalibrated waits left optimistic."""
from pathlib import Path
import hashlib,json
from dependency_model import get_path
from single_loop_bound import evaluate_loop
p=Path(__file__).resolve().parent
audit=json.loads((p/'load_wait_path_audit.json').read_text())
assert hashlib.sha256((p/'ldred32.sass').read_bytes()).hexdigest()==audit['sass_sha256']
cal=json.loads((p/'local_load_result_model.json').read_text())
assert cal['result_cycles']==30 and not cal['full_fa_timing_used']
tma_cal=json.loads((p/'tma_read_result_model.json').read_text())
assert not tma_cal['full_fa_timing_used']
assert tma_cal['plain_operand_read_cycles']==13 and tma_cal['multicast_operand_read_cycles']==14
path=get_path(p/'ldred32.sass',[(0xe340,0xf900)])
assert len(path)==348
def evaluate(ldl=0,tma_read=0,tma_multicast_read=None):
    if tma_multicast_read is None:tma_multicast_read=tma_read
    def latency(i,k):
        if k=='wrbar':
            if i['asm'].startswith('SYNCS.PHASECHK'):return 61
            if i['asm'].startswith('LDL.64 '):return ldl
        if k=='rdbar' and i['asm'].startswith('UTMALDG.'):
            return tma_multicast_read if '.MULTICAST.' in i['asm'] else tma_read
        return 0
    r=evaluate_loop(path,latency)
    r['cycles_per_kv_tile']=r['cycles']/4
    r['parameters']=dict(ready_check=61,regular_ldl_result=ldl,
        ldllu_result=0,tma_operand_read=tma_read,tma_multicast_operand_read=tma_multicast_read,unknown_other_delays=0)
    return r
baseline=evaluate();calibrated=evaluate(30)
assert baseline['cycles_per_kv_tile']==calibrated['cycles_per_kv_tile']==258.25
with_tma=evaluate(30,13,14)
scenarios=[]
for ldl in (0,30,64,128,256,512,1024):
    for tma in (0,12,32,64,128,256):
        r=evaluate(ldl,tma)
        scenarios.append(dict(HYPOTHETICAL_ldl_result=ldl,HYPOTHETICAL_tma_read=tma,
            cycles_per_kv_tile=r['cycles_per_kv_tile']))
result=dict(status='Conditional intrinsic-loader bound only; not a complete loader/pipeline model',
    kv_unroll=4,baseline=baseline,with_independent_ldl_result=calibrated,
    with_independent_tma_read=with_tma,
    conditional_cycles_per_kv_tile=with_tma['cycles_per_kv_tile'],
    full_fa_timing_used=False,sensitivity_only=scenarios,
    limitations=['Default LDL.64 conditional result parameter only; LDL.LU remains uncalibrated',
        'TMA operand read transfers isolated unswizzled 4D boundary floors 13/14 to native FA',
        'TMA data completion, local-store reads, S2UR and cache misses remain uncalibrated',
        'All asynchronous slots assumed already ready; no load/MMA slot feedback graph included',
        'Earlier outstanding scoreboard setters omitted; latest-setter graph is optimistic',
        'Predicated issue and ready-check transfer assumptions match existing native model',
        'This small intrinsic bound does not prove loader cannot be the actual bottleneck'])
(p/'loader_cycle_bound.json').write_text(json.dumps(result,indent=2))
print('LOADER_MODEL_PASS',with_tma['cycles'],'cycles/4KV =',with_tma['cycles_per_kv_tile'],'cycles/KV')
