"""Verify loaded SASS, then infer a composite completion-to-wait model.

Fit endpoints commands 1 and 8; commands 2 and 4 are independent held-out sizes.
Never call the fitted intercept pure tensor-core hardware latency.
"""
from pathlib import Path
import csv,hashlib,json,re
ROOT=Path(__file__).resolve().parent
audit=json.loads((ROOT/'mma_boundary_patch_audit.json').read_text())
source=ROOT/'ncu_mma_boundary_try0.source.csv'
loaded={};current=None
for row in csv.reader(source.open()):
    if row and row[0]=='Kernel Name':
        m=re.search(r'mma_probe<\(int\)128, \(bool\)([01]), \(int\)([1248])>',row[1]);assert m,row[1]
        current=(int(m[1]),int(m[2]));loaded.setdefault(current,{})
    elif current is not None and row and row[0].startswith('0x'):
        address=int(row[0],16);instruction=row[1].strip().rstrip(';')
        if address in loaded[current]:assert loaded[current][address]==instruction
        loaded[current][address]=instruction
assert len(loaded)==8,len(loaded)
sass=(ROOT/'mma_ready_handoff_boundary.sass').read_text()
pattern=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
checks=[]
def normalize(s):
    s=re.sub(r'\b(tmem|gdesc|idesc),\s*\[',r'\1[',s)
    return ' '.join(s.replace('.reuse','').split())
for part in sass.split('Function : ')[1:]:
    name=part.splitlines()[0].strip();m=re.search(r'ELb([01])ELi([1248])EE',name);key=(int(m[1]),int(m[2]))
    ins=[dict(pc=int(v[1],16),asm=v[2].strip(),hi=int(v[4],16)) for v in re.finditer(pattern,part)]
    first=next(k for k,i in enumerate(ins) if i['asm'].startswith('UTCQMMA'))
    assert 'SR_CLOCKLO' in ins[first-1]['asm']
    assert (ins[first-1]['hi']>>41)&15==1
    assert (ins[first]['hi']>>52)&63==0
    c=next(x for x in audit['changed_functions'] if x['function']==name)
    base=min(loaded[key]);actual={a-base:s for a,s in loaded[key].items()}
    region=[i for i in ins if int(c['old_clock_pc'],16)<=i['pc']<=int(c['first_mma_pc'],16)]
    for i in region:assert normalize(actual[i['pc']])==normalize(i['asm']),(name,i,actual.get(i['pc']))
    clocks=[k for k,i in enumerate(ins) if 'SR_CLOCKLO' in i['asm']];assert len(clocks)==5
    end=clocks[4];exit_path=ins[end-2:end]
    assert 'BRA ' in exit_path[0]['asm'] and exit_path[1]['asm'].startswith('BSYNC'),exit_path
    exit_cost=sum((i['hi']>>41)&15 for i in exit_path);assert exit_cost==10
    checks.append(dict(ts=key[0],commands=key[1],loaded_region_matches=True,
        start_clock_pc=hex(ins[first-1]['pc']),first_mma_pc=hex(ins[first]['pc']),
        clock_to_mma_encoded_delay=1,consumer_ready_branch_to_clock_encoded_delay=exit_cost,
        consumer_exit=[dict(pc=hex(i['pc']),asm=i['asm']) for i in exit_path]))
rows=json.loads((ROOT/'mma_boundary_try0.summary.json').read_text());fits=[]
for ts in (0,1):
    for consumers in (1,4,8):
        vals={r['commands']:r for r in rows if r['ts']==ts and r['consumers']==consumers}
        assert sorted(vals)==[1,2,4,8]
        slope=(vals[8]['ready_min']-vals[1]['ready_min'])/7
        intercept=vals[1]['ready_min']-slope
        holdout={str(n):vals[n]['ready_min']-(n*slope+intercept) for n in (2,4)}
        assert slope==64 and all(x==0 for x in holdout.values())
        fits.append(dict(ts=ts,consumers=consumers,k32_service_cycles=slope,
            timed_composite_intercept=intercept,
            conditional_service_to_ready_branch_tail=intercept-11,
            fit_commands=[1,8],held_out_residuals=holdout,
            interpretation='Composite intrinsic initiation/completion/commit/notification tail after removing 1+10 encoded clock-boundary cycles, not pure TC latency'))
result=dict(status='loaded SASS verified; exact held-out service/composite-tail fit',
    loaded_report=str(source.name),loaded_source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
    patched_binary_sha256=audit['patched_sha256'],loaded_kernels=checks,fits=fits,
    limitations=['Moving start clock removes setup from bracket; computational instructions unchanged',
        'Subtraction assumes equal same-SM CS2R timestamp offset and encoded exit delays under idle test conditions',
        'Use 1-consumer tail for an optimistic transfer; 4/8 consumers add measured fanout/issue delay',
        'Native FA mixed SS/TS sequence and contended pipeline still need validation',
        'No complete FA measured cycles or FLOPS are model inputs'])
(ROOT/'mma_boundary_model.json').write_text(json.dumps(result,indent=2))
print(json.dumps(dict(loaded_kernels=len(checks),fits=fits),indent=2))
