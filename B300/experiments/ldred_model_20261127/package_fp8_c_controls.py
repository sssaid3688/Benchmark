"""Prepare reviewed text-only transfer; raw device/output bytes stay archived."""
from pathlib import Path
import hashlib,json,tarfile,zipfile
p=Path(__file__).resolve().parent
sha=lambda b:hashlib.sha256(b).hexdigest()
raw=json.loads((p/'fp8_c_controls_raw_manifest.json').read_text())
assert sha((p/raw['archive']).read_bytes())==raw['sha256']
dependencies={'fp8_overlap_pure.cubin','fp8_overlap_pure.sass','fp8_overlap_static_audit.json',
              'fp8_overlap_probe.cu','run_ablation.py'}
names={r['name'] for r in raw['files'] if '/' not in r['name'] and r['name'] not in dependencies
       and Path(r['name']).suffix in {'.py','.cu','.sass','.json','.jsonl','.log','.txt'}}
extras=['CONTINUATION.md','THEORETICAL_CEILING.md','FP8_RESOURCE_AND_OPERAND_CONTENTION.md',
        'FP8_C_SOURCE_AND_WORK_RATIO.md','ceiling_comparison.py','ceiling_comparison.json',
        'verify_fp8_c_controls_archive.py','package_fp8_c_controls.py']
raw_docs=p/'fp8_c_controls_documents_raw.tar.gz';assert not raw_docs.exists()
with tarfile.open(raw_docs,'w:gz') as t:
    for n in extras:t.add(p/n,arcname=n,recursive=False)
names.update(extras);names.add('fp8_c_controls_raw_manifest.json')
records=[];normalizations=[]
for name in sorted(names):
    f=p/name;before=f.read_bytes();s=before.decode('utf-8')
    after=('\n'.join(line.rstrip() for line in s.splitlines()).rstrip('\n')+'\n').encode('utf-8')
    if before!=after:
        normalizations.append(dict(name=name,raw_sha256=sha(before),canonical_sha256=sha(after)))
        f.write_bytes(after)
    records.append(dict(name=name,bytes=len(after),sha256=sha(after)))
manifest=dict(status='612 configurations validated; complete FA bottleneck model remains unfinished',
    files=records,format_normalizations=normalizations,
    raw_archive=dict(name=raw['archive'],bytes=raw['bytes'],sha256=raw['sha256']),
    documents_raw_archive=dict(name=raw_docs.name,bytes=raw_docs.stat().st_size,sha256=sha(raw_docs.read_bytes())),
    source_and_binary_audit_hashes_refer_to_original_raw_bytes=True,overall_goal_complete=False)
mf=p/'fp8_c_controls_followup_manifest.json';mf.write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8',newline='\n')
bundle=p/'fp8_c_controls_text_transfer.zip'
with zipfile.ZipFile(bundle,'w',zipfile.ZIP_DEFLATED) as z:
    for n in sorted(names|{mf.name}):z.write(p/n,n)
print(json.dumps(dict(files=len(records),normalizations=len(normalizations),transfer_bytes=bundle.stat().st_size,
    raw_docs_sha256=manifest['documents_raw_archive']['sha256'])))
