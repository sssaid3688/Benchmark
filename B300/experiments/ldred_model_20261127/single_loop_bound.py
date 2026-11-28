"""Optimistic loop recurrence from encoded issue gaps and result/read tags.

Track the latest syntactic tag setter, as in the existing FA model. Earlier
outstanding setters and unknown delays are omitted, never treated as zero-cost
facts about the hardware. No measured kernel duration is an input.
"""
from dataclasses import asdict
from pipeline_cycle_bound import Edge,collapse_zero_lag,maximum_cycle_mean

def evaluate_loop(path, latency_for):
    names=[hex(i['pc']) for i in path]
    edges=[Edge(names[j],names[(j+1)%len(names)],int(j+1==len(names)),
        max(1,i['stall']),'encoded_issue_delay') for j,i in enumerate(path)]
    setters={}
    for i in path:
        for kind in ('wrbar','rdbar'):
            if i[kind]<6:setters[i[kind]]=(i,-1,kind)
    extra=[]
    for i in path:
        for bit in range(6):
            if i['wait']&(1<<bit) and bit in setters:
                origin,iteration,kind=setters[bit]
                latency=latency_for(origin,kind)
                assert latency>=0
                if latency:
                    e=Edge(hex(origin['pc']),hex(i['pc']),-iteration,latency,
                           kind+':'+origin['asm'].split()[0])
                    edges.append(e);extra.append(e)
        for kind in ('wrbar','rdbar'):
            if i[kind]<6:setters[i[kind]]=(i,0,kind)
    boundary,compressed=collapse_zero_lag(names,edges)
    period,cert=maximum_cycle_mean(boundary,compressed)
    full=[e for item in cert for e in item['path']]
    assert sum(e.cycles for e in full)/sum(e.lag for e in full)==float(period)
    return dict(cycles=float(period),exact=str(period),instructions=len(path),
        encoded_issue_sum=sum(max(1,i['stall']) for i in path),
        added_edges=[asdict(e) for e in extra],certificate=[asdict(e) for e in full])
