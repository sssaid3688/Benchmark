"""Confirm that native deferred BAR actually permits the early CS2R."""
import csv,hashlib,json,re,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
prefix=OUT/f'ncu_named_release_try{next_attempt(OUT/"ncu_named_release")}'
cmd=[NCU,'--clock-control','none','--cache-control','none','--target-processes','all',
     '--kernel-name-base','mangled','--kernel-id','::regex:^_Z13named_release:181',
     '--launch-count','1','--section','SourceCounters','--export',str(prefix),
     str(BIN/'b300_fa_named_release_early'),'--allow-early']
if not monitored_run(cmd,prefix,timeout=180):raise RuntimeError('Profile interrupted; inspect before retry')
source=prefix.with_suffix('.source.csv')
with source.open('w') as f:
    subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','source','--print-source','sass','--csv'],stdout=f,check=True)
loaded={};header=None
for row in csv.reader(source.open()):
    if row and row[0]=='Address':header=row
    elif row and row[0].startswith('0x') and header and 'Instructions Executed' in header:
        loaded[int(row[0],16)]=(row[1].strip().rstrip(';'),int(row[header.index('Instructions Executed')].replace(',','')))
base=min(loaded);actual={a-base:v for a,v in loaded.items()}
patch=json.loads((OUT/'named_release_patch_audit.json').read_text())
def norm(s):return ' '.join(s.replace('.reuse','').split())
checks=[]
for m in re.finditer(r'/\*([0-9a-f]+)\*/\s+([^;]+);',(OUT/'named_release_early.sass').read_text()):
    pc=int(m[1],16);asm=m[2].strip()
    if int(patch['start_pc'],16)-16<=pc<=int(patch['stop_pc'],16):
        assert norm(actual[pc][0])==norm(asm),(hex(pc),actual.get(pc),asm)
        assert actual[pc][1]==8*128
        checks.append(dict(pc=hex(pc),asm=asm,warp_executions=actual[pc][1]))
assert len(checks)==4
result=dict(loaded_rotated_clock_region_matches=True,checks=checks,profile_timing_used=False,
    source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),early_sha256=patch['hashes']['early'],
    conclusion='The early end clock is truly after the native deferred BAR; it is not a completion timestamp.',
    caveat='Read-scoreboard wait alone also failed unprofiled host completion validation; no named-barrier release latency is inferred.')
(OUT/'named_release_loaded_audit.json').write_text(json.dumps(result,indent=2))
print('NAMED_RELEASE_LOADED_CODE_PASS_EARLY_STAMP_REJECTED',flush=True)
