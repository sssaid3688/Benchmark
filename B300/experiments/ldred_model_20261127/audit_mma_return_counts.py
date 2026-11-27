"""Deterministic loaded instruction counts; no profiling timing is used."""
from pathlib import Path
import csv,json,re,hashlib
r=Path(__file__).resolve().parent
source=r/'ncu_mma_return_try0.source.csv'
parts={};key=None;header=None
for row in csv.reader(source.open()):
 if row and row[0]=='Kernel Name':
  m=re.search(r'mma_return_probe<\(int\)128, \(bool\)([01]), \(int\)([1248])>',row[1]);assert m
  key=(int(m[1]),int(m[2]));parts.setdefault(key,{})
 elif row and row[0]=='Address':header=row
 elif row and row[0].startswith('0x') and header:
  parts[key][int(row[0],16)]=dict(zip(header,row))
out=[]
for key,rows in sorted(parts.items()):
 mma=[d for d in rows.values() if 'UTCQMMA.' in d['Source']]
 assert len(mma)==key[1] and all(int(d['Instructions Executed'])==128 for d in mma)
 base=min(rows);first=min(int(d['Address'],16) for d in mma)
 last=min(a for a,d in rows.items() if a>first and 'LDTM' in d['Source'])
 returns=[d for a,d in rows.items() if first<a<last and 'SYNCS.ARRIVE.TRANS64.RED.A1T0' in d['Source']]
 assert len(returns)==1
 d=returns[0]
 assert int(d['Instructions Executed'])==256
 assert int(d['Predicated-On Thread Instructions Executed'])==8192
 out.append(dict(ts=key[0],commands=key[1],mma_count=key[1],each_mma_executions=128,return_pc=hex(int(d['Address'],16)-base),return_warp_executions=256,return_predicated_threads=8192))
assert len(out)==8
result=dict(status='loaded SASS and exact deterministic dynamic-count audit passed',profile_mode=2,profile_consumers_per_cta=1,rounds=128,kernels=out,source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),timing_used=False)
(r/'mma_return_loaded_count_audit.json').write_text(json.dumps(result,indent=2))
print('MMA_RETURN_DYNAMIC_COUNTS_PASS',len(out))
