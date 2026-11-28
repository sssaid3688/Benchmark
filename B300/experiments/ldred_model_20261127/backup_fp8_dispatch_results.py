"""Verify every local backup entry, including immutable raw archives."""
from pathlib import Path
import hashlib,json,zipfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
mf='fp8_dispatch_results_followup_manifest.json';m=json.loads((p/mf).read_text())
names={mf,'fp8_dispatch_results_followup_commit.json'}
for r in m['files']+m['archives']:
    b=(p/r['name']).read_bytes();assert len(b)==r['bytes'] and sha(b)==r['sha256'];names.add(r['name'])
c=json.loads((p/'fp8_dispatch_results_followup_commit.json').read_text())
assert c['diff_check']=='PASS' and c['observed_FA_data_unchanged'] and not c['goal_complete']
f=p/'followup_fp8_dispatch_results_20261128.zip';assert not f.exists();records=[]
with zipfile.ZipFile(f,'w',zipfile.ZIP_DEFLATED) as z:
    for name in sorted(names):
        b=(p/name).read_bytes();records.append(dict(name=name,bytes=len(b),sha256=sha(b)));z.writestr(name,b)
with zipfile.ZipFile(f) as z:
    assert z.testzip() is None and set(z.namelist())==names
    for r in records:
        b=z.read(r['name']);assert len(b)==r['bytes'] and sha(b)==r['sha256']
out=dict(archive=f.name,bytes=f.stat().st_size,sha256=sha(f.read_bytes()),commit=c['commit'],files=records,
         all_entries_verified=True,goal_complete=False)
(p/'fp8_dispatch_results_followup_backup_manifest.json').write_text(json.dumps(out,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps({k:v for k,v in out.items() if k!='files'}),'FILES',len(records))
