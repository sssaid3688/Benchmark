"""Exact clock-stall-only controls; all other bytes remain identical."""
from pathlib import Path
import re,struct,json,hashlib,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
a=json.loads((p/'tmem_publish_patch_audit.json').read_text())
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
rows=[]
for base,prefix in [('tmem_publish_boundary','tmem_publish_gap'),('tmem_publish_native_path','tmem_publish_native_path_gap')]:
 raw=(p/base).read_bytes();s=(p/(base+'.sass')).read_text()
 m=next(m for m in re.finditer(pat,s) if int(m[1],16)==int(a['start_pc'],16))
 assert 'SR_CLOCKLO' in m[2];lo,hi=int(m[3],16),int(m[4],16)
 needle=struct.pack('<QQ',lo,hi);assert raw.count(needle)==1
 for gap in (3,11):
  newhi=(hi&~(15<<41))|(gap<<41);new=raw.replace(needle,struct.pack('<QQ',lo,newhi));name=f'{prefix}{gap}';f=p/name
  if f.exists():assert f.read_bytes()==new,'Do not overwrite a different prior artifact'
  else:f.write_bytes(new);f.chmod(0o755)
  diff=[i for i,(u,v) in enumerate(zip(raw,new)) if u!=v];assert len(diff)==1
  rows.append(dict(base=base,name=name,gap=gap,sha256=hashlib.sha256(new).hexdigest(),changed_byte_offsets=diff))
  out=subprocess.check_output([dump,'--dump-sass',str(f)],text=True);(p/(name+'.sass')).write_text(out)
(p/'tmem_publish_gap_controls_audit.json').write_text(json.dumps(dict(only_change='start CS2R stall field',minimum_gap=3,producer_data_min_gap=7,producer_pointer_min_gap=9,variants=rows),indent=2))
print('GAP_CONTROLS_PASS')
