"""Sensitivity only. Hypothetical costs are NOT accepted model parameters."""
from pathlib import Path
import json
from pipeline_cycle_bound import build,Edge,collapse_zero_lag,maximum_cycle_mean
p=Path(__file__).resolve().parent
params=json.loads((p/'pipeline_cycle_commit_read.json').read_text())['parameters']
rows=[]
for c in (0,38,66,75,85,100,128,192,256,384):
 nodes,edges=build(params)
 for role in ('g0','g1'):edges.append(Edge(f'{role}:abe0','mma:2fb0',1,c,'HYPOTHETICAL_local_P_publication'))
 boundary,compressed=collapse_zero_lag(nodes,edges);period,cert=maximum_cycle_mean(boundary,compressed)
 rows.append(dict(hypothetical_publication=c,recurrence=float(period),reasons=sorted(set(e.reason for x in cert for e in x['path']))))
(p/'tmem_publication_sensitivity.json').write_text(json.dumps(dict(status='Sensitivity only; no new accepted parameter or FA timing input',rows=rows),indent=2))
print([(x['hypothetical_publication'],x['recurrence']) for x in rows])
