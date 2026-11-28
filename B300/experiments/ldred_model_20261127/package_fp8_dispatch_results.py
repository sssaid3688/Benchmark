"""Package explicit owned text; raw GPU/CPU bytes are already immutable."""
from pathlib import Path
import hashlib,json,tarfile,zipfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
names=set();archives=[]
for mf in ['fp8_dispatch_results_raw_manifest.json','pipeline_resource_windows_raw_manifest.json']:
    raw=json.loads((p/mf).read_text());b=(p/raw['archive']).read_bytes()
    assert len(b)==raw['bytes'] and sha(b)==raw['sha256']
    archives.append(dict(name=raw['archive'],bytes=len(b),sha256=sha(b)))
    excluded=set(raw['dependencies'])|set(raw.get('large_proof_files',[]))
    names|={r['name'] for r in raw['files'] if '/' not in r['name'] and r['name'] not in excluded
            and Path(r['name']).suffix in {'.py','.sass','.json','.jsonl','.log','.csv'}}
    names.add(mf)
extras=['CONTINUATION.md','THEORETICAL_CEILING.md','FP8_SOURCE_SWAP_AND_YIELD.md','FP8_DISPATCH_RESULTS.md',
        'PIPELINE_RESOURCE_WINDOWS.md','write_resource_window_report.py','ceiling_comparison.py','ceiling_comparison.json',
        'audit_resource_window_predication.py','resource_window_predication_audit.json',
        'verify_fp8_dispatch_results_archive.py','fp8_dispatch_results_local_verification.json',
        'package_fp8_dispatch_results.py','commit_fp8_dispatch_results.py','backup_fp8_dispatch_results.py']
docs=p/'fp8_dispatch_results_documents_raw.tar.gz';assert not docs.exists()
with tarfile.open(docs,'w:gz') as t:
    for name in extras:t.add(p/name,arcname=name,recursive=False)
archives.append(dict(name=docs.name,bytes=docs.stat().st_size,sha256=sha(docs.read_bytes())))
names.update(extras);records=[];changes=[]
for name in sorted(names):
    f=p/name;b=f.read_bytes();normalized=('\n'.join(s.rstrip() for s in b.decode('utf-8').splitlines()).rstrip('\n')+'\n').encode()
    if b!=normalized:
        changes.append(dict(name=name,raw_sha256=sha(b),canonical_sha256=sha(normalized)));f.write_bytes(normalized)
    if name.endswith('.py'):compile(normalized,name,'exec')
    records.append(dict(name=name,bytes=len(normalized),sha256=sha(normalized)))
m=dict(status='450 GPU controls and inductive theoretical resource-window certificates verified',files=records,
       archives=archives,format_normalizations=changes,audit_hashes_refer_to_original_raw_bytes=True,
       large_proofs_retained_in_cpu_raw_archive=True,overall_goal_complete=False)
mf='fp8_dispatch_results_followup_manifest.json';assert not (p/mf).exists();(p/mf).write_text(json.dumps(m,indent=2)+'\n',encoding='utf-8',newline='\n')
zpath=p/'fp8_dispatch_results_text_transfer.zip';assert not zpath.exists()
with zipfile.ZipFile(zpath,'w',zipfile.ZIP_DEFLATED) as z:
    for name in sorted(names|{mf}):z.write(p/name,name)
print('TEXT_PACKAGE',len(records),'NORMALIZATIONS',len(changes),'BYTES',zpath.stat().st_size)
