"""Build a register-resident clock trace scaffold; audit before any GPU launch."""
from pathlib import Path
import hashlib,json,re,subprocess,sys
p=Path(__file__).resolve().parent
cuda='/usr/local/cuda-13.0/bin'
ptx=p/'scheduler_clock_trace.ptx';cubin=p/'scheduler_clock_trace_scaffold.cubin'
audit_existing='--audit-existing' in sys.argv
assert (ptx.exists() and cubin.exists()) if audit_existing else (not ptx.exists() and not cubin.exists())
lines=['.version 9.0','.target sm_103a','.address_size 64',
       '.visible .entry scheduler_clock_trace(.param .u64 output, .param .u32 mask) .maxntid 512,1,1 {',
       '.reg .b64 out,addr,off,clk<32>; .reg .b32 tid,wid,sm,maskv,w,bit,active; .reg .pred enabled;',
       'ld.param.u64 out,[output]; ld.param.u32 maskv,[mask];',
       'mov.u32 tid,%tid.x; mov.u32 wid,%warpid; mov.u32 sm,%smid;',
       'shr.u32 w,tid,5; shl.b32 bit,1,w; and.b32 active,bit,maskv; setp.ne.u32 enabled,active,0;',
       'mul.wide.u32 off,tid,272; add.u64 addr,out,off;',
       'bar.sync 0;', '@!enabled bra SKIP_CLOCKS;']
for i in range(32):
    lines.append(f'mov.u64 clk{i},%clock64;')
    lines += ['nanosleep.u32 0;']*8
lines+=['SKIP_CLOCKS:','bar.sync 0;','st.global.u32 [addr],wid; st.global.u32 [addr+4],sm;',
        'st.global.u32 [addr+8],active; st.global.u32 [addr+12],tid;','@!enabled bra EXIT_TRACE;']
for i in range(32):lines.append(f'st.global.u64 [addr+{16+8*i}],clk{i};')
lines+=['EXIT_TRACE:','ret;','}']
if not audit_existing:ptx.write_text('\n'.join(lines)+'\n')
else:assert ptx.read_text()=='\n'.join(lines)+'\n'
cmd=[cuda+'/ptxas','-arch=sm_103a','-v',str(ptx),'-o',str(cubin)]
if not audit_existing:
    r=subprocess.run(cmd,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    (p/'scheduler_clock_trace_build.log').write_text(r.stdout);assert r.returncode==0,r.stdout
sass=subprocess.check_output([cuda+'/cuobjdump','--dump-sass',str(cubin)],text=True)
(p/'scheduler_clock_trace_scaffold.sass').write_text(sass)
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
xs=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,sass)]
clocks=[x for x in xs if 'SR_CLOCKLO' in x['asm']]
sleeps=[x for x in xs if x['asm'].startswith('NANOSLEEP')]
assert len(clocks)==32 and len(sleeps)==256,(len(clocks),len(sleeps))
assert not any('LDL' in x['asm'] or 'STL' in x['asm'] for x in xs)
first=clocks[0]['pc'];last=clocks[-1]['pc']+9*16
region=[x for x in xs if first<=x['pc']<=last]
assert len(region)==320
for i in range(32):
    assert region[10*i]==clocks[i]
    assert all(x['asm'].startswith('NANOSLEEP') for x in region[10*i+1:10*i+9])
    assert region[10*i+9]['asm']=='NOP'
assert all(x['pc']>last for x in xs if 'STG' in x['asm'])
resources=subprocess.check_output([cuda+'/cuobjdump','--dump-resource-usage',str(cubin)],text=True)
(p/'scheduler_clock_trace_resources.txt').write_text(resources)
out=dict(status='SCAFFOLD STATIC PASS; contains NANOSLEEP and must not be measured',command=cmd,
         cubin_sha256=hashlib.sha256(cubin.read_bytes()).hexdigest(),clocks=clocks,
         filler_pcs=[x['pc'] for x in sleeps],timed_region=[first,last],resources=resources,
         all_stores_after_timed_region=True,no_local_spill=True)
(p/'scheduler_clock_trace_scaffold_audit.json').write_text(json.dumps(out,indent=2)+'\n')
print('CLOCK_TRACE_SCAFFOLD_PASS',hex(first),hex(last),resources,flush=True)
