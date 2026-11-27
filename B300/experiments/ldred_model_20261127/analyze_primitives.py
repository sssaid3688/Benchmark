#!/usr/bin/env python3
"""Fit independently calibrated cycle slopes; expose residuals and intercepts."""
from collections import defaultdict
import json
from pathlib import Path
import sys

def fit(x,y):
    xm=sum(x)/len(x);ym=sum(y)/len(y)
    slope=sum((a-xm)*(b-ym) for a,b in zip(x,y))/sum((a-xm)**2 for a in x)
    intercept=ym-slope*xm
    pred=[intercept+slope*a for a in x]
    ss=sum((b-ym)**2 for b in y)
    residual=[b-p for b,p in zip(y,pred)]
    return {'slope':slope,'intercept':intercept,'r_squared':1-sum(r*r for r in residual)/ss if ss else 1,
            'residual_cycles':residual,'adjacent_slopes':[(y[i+1]-y[i])/(x[i+1]-x[i]) for i in range(len(x)-1)]}

if __name__=='__main__':
    path=Path(sys.argv[1]);groups=defaultdict(list)
    for line in path.read_text().splitlines():
        if not line.startswith('{'):continue
        row=json.loads(line)
        if 'iterations' not in row:continue
        key=(row.get('op',str(row.get('mode'))),row.get('ilp',1),row['warps'])
        groups[key].append(row)
    results=[]
    for (op,ilp,warps),data in sorted(groups.items()):
        data.sort(key=lambda r:r['iterations'])
        x=[r['iterations']*r.get('unroll',1) for r in data]
        r=fit(x,[r['min_cycles'] for r in data])
        r.update(op=op,ilp=ilp,warps=warps)
        if 'mode' in data[0]:
            r['interpretation']='TMEM load + optional max + SHFL/address/control chain; not isolated load latency'
            r['cycles_per_load_max_address_iteration']=r['slope']
        else:
            r['lane_target_instructions_per_sm_cycle']=warps*32*ilp/r['slope']
            r['cycles_per_target_instruction_aggregate']=r['slope']/ilp
            r['interpretation']='serial dependency chain' if ilp==1 else 'ILP issue interval; not dependency latency'
            if op=='CVT2':r['interpretation']+='; includes two LOP3 feedback operations per conversion'
            if op=='CVT_WITH_PRMT_NORMAL':r['interpretation']+='; includes PRMT normal-domain feedback; not pure CVT latency'
            if op=='CVT_RAW_SUBNORMAL_FEEDBACK':r['interpretation']+='; feedback FP32 becomes subnormal; applies to this input domain only'
            if op=='READY_MBAR_WITH_SELP':r['interpretation']+='; ready barrier plus predicated wait instructions and SELP address feedback'
            if op=='NAMED_BAR':r['interpretation']='CTA rendezvous service and release chain, not an arithmetic instruction'
        r['input_points']=data
        r['median_fit']=fit(x,[v['median_cycles'] for v in data])
        results.append(r)
    path.with_suffix('.fit.json').write_text(json.dumps(results,indent=2))
    print(json.dumps(results,indent=2))
