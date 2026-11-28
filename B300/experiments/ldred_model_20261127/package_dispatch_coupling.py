"""Package explicit owned text; raw GPU/CPU bytes are already immutable."""
from pathlib import Path
import hashlib,json,tarfile,zipfile
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
names=set();archives=[]
for mf in ['dispatch_coupling_gpu_raw_manifest.json','dispatch_coupling_cpu_raw_manifest.json']:
    raw=json.loads((p/mf).read_text());b=(p/raw['archive']).read_bytes()
    assert len(b)==raw['bytes'] and sha(b)==raw['sha256']
    archives.append(dict(name=raw['archive'],bytes=len(b),sha256=sha(b)))
    excluded=set(raw['dependencies'])|set(raw.get('large_proof_files',[]))
    names|={r['name'] for r in raw['files'] if '/' not in r['name'] and r['name'] not in excluded
            and Path(r['name']).suffix in {'.py','.sass','.json','.jsonl','.log','.csv'}}
    names.add(mf)
extras=['CONTINUATION.md','THEORETICAL_CEILING.md','PIPELINE_RESOURCE_WINDOWS.md','FP8_DISPATCH_RESULTS.md',
        'DISPATCH_COUPLING_AND_FIXED_POINT.md','dispatch_yield_candidate.py','ceiling_comparison.py','ceiling_comparison.json',
        'verify_dispatch_coupling_archive.py','dispatch_coupling_local_verification.json',
        'create_dispatch_coupling_checkpoint.py','package_dispatch_coupling.py','commit_dispatch_coupling.py','backup_dispatch_coupling.py']
docs=p/'dispatch_coupling_documents_raw.tar.gz';assert not docs.exists()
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
m=dict(status='234 GPU coupling controls and independent fixed-point/rejected-policy proofs verified',files=records,
       archives=archives,format_normalizations=changes,audit_hashes_refer_to_original_raw_bytes=True,
       large_proofs_retained_in_cpu_raw_archive=True,overall_goal_complete=False)
mf='dispatch_coupling_followup_manifest.json';assert not (p/mf).exists();(p/mf).write_text(json.dumps(m,indent=2)+'\n',encoding='utf-8',newline='\n')
zpath=p/'dispatch_coupling_text_transfer.zip';assert not zpath.exists()
with zipfile.ZipFile(zpath,'w',zipfile.ZIP_DEFLATED) as z:
    for name in sorted(names|{mf}):z.write(p/name,name)
print('TEXT_PACKAGE',len(records),'NORMALIZATIONS',len(changes),'BYTES',zpath.stat().st_size)
