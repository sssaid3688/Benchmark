"""Read already archived valid native-PC data. No new profiling, no latency inference."""
from pathlib import Path
import csv,hashlib,json
p=Path(__file__).resolve().parent
f=p/'ncu_model_instruction_source.csv';digest=hashlib.sha256(f.read_bytes()).hexdigest()
assert digest=='eee3cade789d2dd9aadd9fd10d77938377f00072d50b44f088498b8c5d9b72e0'
with f.open(newline='') as stream:
    reader=csv.reader(stream);kernel=next(reader)[1];header=next(reader);raw=list(reader)
base=int(raw[0][0],16)
rows={int(r[0],16)-base:dict(zip(header,r)) for r in raw}
value=lambda r,k:int(r[k].replace(',','') or 0)
fields=['stall_long_sb','stall_long_sb (Not Issued)','stall_dispatch','stall_dispatch (Not Issued)',
        'stall_short_sb','stall_short_sb (Not Issued)','stall_barrier','stall_barrier (Not Issued)']
totals={k:sum(value(r,k) for r in rows.values()) for k in fields}
roles={0x7c90:'correction: wait for softmax stats C',0x9b90:'softmax: wait for QK score S',
       0x132c0:'epilogue: retry while awaiting final O (not a per-KV stage)'}
targets={}
for pc,role in roles.items():
    r=rows[pc];assert ('BRA' if pc!=0x132c0 else 'NANOSLEEP') in r['Source']
    targets[hex(pc)]=dict(role=role,source=r['Source'],counts={k:value(r,k) for k in fields},
        fraction_of_exported_long_sb=value(r,'stall_long_sb')/totals['stall_long_sb'])
out=dict(status='PASS: archived source hash matched',source_file=f.name,sha256=digest,
         kernel=kernel,exported_totals=totals,selected_wait_sites=targets,
         wait_site_combined_fraction=sum(targets[hex(pc)]['counts']['stall_long_sb'] for pc in [0x7c90,0x9b90])/totals['stall_long_sb'],
         limitations=['Warp state sample counts are not per-instruction latency or elapsed cycles.',
                     'Roles have different numbers of warps; sample ranking is not critical-path ranking.',
                     'Source instrumentation can perturb synchronization; use only to choose hypotheses.',
                     'Exported per-PC totals need not equal whole-kernel totals; do not mix denominators.',
                     'No quarantined globaltimer report was read; no profiler was run.'],
         new_theoretical_parameters=[])
(p/'native_wait_samples_audit.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps(dict(totals=totals,wait_site_fraction=out['wait_site_combined_fraction']),indent=2))
