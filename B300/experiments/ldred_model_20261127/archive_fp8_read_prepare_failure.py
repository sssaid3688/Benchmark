from pathlib import Path
import json,hashlib,tarfile
p=Path(__file__).resolve().parent;f=p/'fp8_read_prepare_rejected.tar.gz'
assert not f.exists()
names=[q for q in p.glob('fp8_read_controls*') if q.is_file()]+[p/'prepare_fp8_read_controls.py',p/'run_fp8_read_controls.py']
records=[]
with tarfile.open(f,'w:gz') as t:
    for q in sorted(names):
        b=q.read_bytes();records.append(dict(name=q.name,bytes=len(b),sha256=hashlib.sha256(b).hexdigest()));t.add(q,arcname=q.name)
note=dict(archive=f.name,bytes=f.stat().st_size,sha256=hashlib.sha256(f.read_bytes()).hexdigest(),files=records,
    failure="nvdisasm rejects FMA all-reuse at21 originally nonreuse/yield-clear PCs: undefined value0xc2 TABLES_opex_7",
    first_failed_pc='0x2d0',gpu_launched=False,
    decision='Retain only original and reuse-cleared arms, both accepted by disassembler; do not alter scheduler yield to force an all-reuse encoding')
(p/'fp8_read_prepare_rejected_manifest.json').write_text(json.dumps(note,indent=2)+'\n')
print('PREPARATION_ONLY_REJECTION_ARCHIVED',len(records),note['sha256'])
