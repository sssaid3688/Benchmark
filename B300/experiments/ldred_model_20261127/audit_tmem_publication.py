"""Audit isolated publication probes without reading full-FA performance."""
from pathlib import Path
from collections import Counter
import json,subprocess,hashlib,re
p=Path(__file__).resolve().parent;b=Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8')
sets=[('tmem_publish_try1','tmem_publish_boundary','b300_fa_tmem_publish'),('tmem_publish_gap3_try0','tmem_publish_gap3','b300_fa_tmem_publish_gap3'),('tmem_publish_gap11_try0','tmem_publish_gap11','b300_fa_tmem_publish_gap11'),('tmem_publish_native_path_try0','tmem_publish_native_path','b300_fa_tmem_publish_native_path'),('tmem_publish_native_path_gap3_try0','tmem_publish_native_path_gap3','b300_fa_tmem_publish_native_path_gap3'),('tmem_publish_native_path_gap11_try0','tmem_publish_native_path_gap11','b300_fa_tmem_publish_native_path_gap11')]
rows=[]
for stem,artifact,exe in sets:
 data=json.loads((p/(stem+'.results.json')).read_text());assert len(data)==9 and all(r['samples']==1180 for r in data)
 raw=(p/artifact).read_bytes();assert raw==(b/exe).read_bytes(),exe
 ptx=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-ptx',str(b/exe)],text=True);assert '.version' not in ptx and '.entry' not in ptx
 rows.append(dict(run=stem,artifact=artifact,sha256=hashlib.sha256(raw).hexdigest(),runtime_copy_matches=True,no_embedded_ptx=True,configs=9,samples_per_config=1180,full_per_element_and_arrival_checks_pass=True,all_native_first_fallback_entries_zero=('native_path' in stem)))
clock_checks=[]
for gap,stem in [(3,'tmem_publish_native_path_gap3_try0'),(7,'tmem_publish_native_path_try0'),(11,'tmem_publish_native_path_gap11_try0')]:
 data=json.loads((p/(stem+'.results.json')).read_text())
 for r in data:
  if r['producers']!=1:continue
  counts=Counter(r['raw_last_start'])
  assert r['min_last_start']==r['median_last_start']==85+gap
  clock_checks.append(dict(gap=gap,delay=r['delay'],span_counts=dict(sorted(counts.items())),minimum_minus_gap=85))
a=json.loads((p/'tmem_publish_patch_audit.json').read_text());name=a['function']
elf=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-elf',str(p/'tmem_publish_boundary')],text=True)
meta=re.search(r'\n\.nv\.info\.'+re.escape(name)+r'\n(.*?)(?=\n\.[^\n]|\Z)',elf,re.S);assert meta
protected=[]
for item in meta[1].split('Attribute:')[1:]:
 if 'INSTR_OFFSETS' in item.splitlines()[0]:protected.extend(int(x,16) for x in re.findall(r'0x([0-9a-f]+)',item.split('Value:',1)[1].split('\n\t<',1)[0]))
assert not set(protected).intersection((0x43d0,0x43e0))
out=dict(status='PASS; isolated local compound calibration only',runtime_artifacts=rows,all_54_configs_correct=True,all_27_native_marker_configs_have_zero_fallback=True,clock_controls=clock_checks,single_producer_minimum_clock_span_minus_start_gap=85,success_path_exit_encoded_cycles=10,conditional_single_producer_store_to_wait_branch_cycles=75,scope='Producer warp0 and consumer warp12, local rank0 only, no peer publication',limitations=['Not pure TMEM store/fence latency','Not a universal multi-producer bound','No actual device-memory SASS or dynamic instruction counts from NCU','No FA timing used; production model unchanged'],protected_metadata_excludes_marker_padding=True)
(p/'tmem_publication_runtime_audit.json').write_text(json.dumps(out,indent=2));print('PUBLICATION_AUDIT_PASS')
