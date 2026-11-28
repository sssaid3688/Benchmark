"""Change only selected packed-FMA opcodes into NOP, preserving scheduling.

At each duty the RZ/alias/distinct-C variants differ only in C operand bytes.
Removed FMA sites also remove their source reads/reuse hints; this is a duty
control, not a proof of a specific register-file or execution-pipe mechanism.
"""
from pathlib import Path
from collections import Counter
import re,json,struct,hashlib,subprocess
p=Path(__file__).resolve().parent;dump='/usr/local/cuda-13.0/bin/cuobjdump'
static=json.loads((p/'fp8_c_rotation_static_audit.json').read_text())
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
parse=lambda text:[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,text)]
enc=lambda rows:b''.join(struct.pack('<QQ',x['lo'],x['hi']) for x in rows)
name='_Z11fp8_overlapILi3ELi1EEvPKmPmS2_iiffff'
records=[];paired={}
for rotation in [-1,0,1]:
    base=next(v for v in static['variants'] if v['rotation']==rotation)
    src=p/base['filename'];raw=src.read_bytes();assert hashlib.sha256(raw).hexdigest()==base['sha256']
    sections={s.splitlines()[0].strip():parse(s) for s in src.with_suffix('.sass').read_text().split('Function : ')[1:]}
    xs=sections[name];fmas=[x for x in xs if 0x250<=x['pc']<=0xa80 and x['asm'].startswith('FFMA2.')]
    assert len(fmas)==128
    registers=[re.search(r' R(\d+),',x['asm'])[1] for x in fmas[:8]]
    assert len(set(registers))==8
    for i,x in enumerate(fmas):
        assert re.search(r' R(\d+),',x['asm'])[1]==registers[i%8]
        # The first FMA waits for input loads (mask 33); its replacement NOP
        # retains that exact wait mask. No FMA creates a scoreboard tag.
        assert (x['hi']>>46)&7==7 and (x['hi']>>49)&7==7
    nop=next(x for x in xs if x['asm']=='NOP')
    resource=subprocess.check_output([dump,'--dump-resource-usage',str(src)],text=True)
    for kept in [0,32,64,96,128]:
        # 16 groups of eight independent chains, evenly selected in groups of4.
        retained={x['pc'] for i,x in enumerate(fmas) if (i//8)%4<kept//32}
        assert len(retained)==kept
        ys=[];changes=[]
        for x in xs:
            y=dict(x)
            if x in fmas and x['pc'] not in retained:
                # Preserve stall/yield/read/write/wait control fields (41..57).
                # Opcode, operands and non-applicable reuse flags become NOP.
                ctrl=((1<<17)-1)<<41
                y['lo']=nop['lo'];y['hi']=(nop['hi']&~ctrl)|(x['hi']&ctrl);y['asm']='NOP'
                assert ((x['hi']^y['hi'])&ctrl)==0
                changes.append(hex(x['pc']))
            ys.append(y)
        assert len(changes)==128-kept and raw.count(enc(xs))==1
        remaining=[x for x in ys if 0x250<=x['pc']<=0xa80 and x['asm'].startswith('FFMA2.')]
        counts=Counter(re.search(r' R(\d+),',x['asm'])[1] for x in remaining)
        assert all(counts[r]==kept//8 for r in registers)
        out=raw.replace(enc(xs),enc(ys));assert len(out)==len(raw)
        label='rz' if rotation<0 else str(rotation)
        stem=f'fp8_fma_duty_{label}_k{kept}';dest=p/(stem+'.cubin');dest.write_bytes(out)
        dis=subprocess.check_output([dump,'--dump-sass',str(dest)],text=True);(p/(stem+'.sass')).write_text(dis)
        got={s.splitlines()[0].strip():parse(s) for s in dis.split('Function : ')[1:]}
        expected=dict(sections);expected[name]=ys;assert got==expected
        assert subprocess.check_output([dump,'--dump-resource-usage',str(dest)],text=True)==resource
        ptx=subprocess.check_output([dump,'--dump-ptx',str(dest)],text=True);assert '.entry' not in ptx and '.version' not in ptx
        if rotation<0:paired[kept]=out
        else:assert sum(a!=b for a,b in zip(paired[kept],out))==384
        records.append(dict(rotation=rotation,fma_per_loop=kept,filename=dest.name,
            sha256=hashlib.sha256(out).hexdigest(),baseline_sha256=base['sha256'],
            replaced_fma_sites=changes,increments_per_chain_per_loop=kept//8,
            all_scheduling_fields_unchanged=True,all_other_instructions_unchanged=True,
            resource_usage_identical=True,no_ptx_fallback=True))

# A common host changes only the CPU golden count and launches only the FMA pair.
old=(p/'fp8_c_rotation_driver.cu').read_text();s=old
anchor='   Bits expected[4][8];'
assert s.count(anchor)==1
s=s.replace(anchor,'   const char* count=getenv("FP8_FMA_KEPT");if(!count){fprintf(stderr,"FMA count required\\n");exit(8);}\n   int kept=atoi(count);if(kept<0||kept>128||kept%32)exit(8);\n'+anchor)
assert s.count('iterations*16')==2;s=s.replace('iterations*16','iterations*(kept/8)')
anchor='run<3,0>(in,out,clocks);run<3,1>(in,out,clocks);run<3,2>(in,out,clocks);'
assert s.count(anchor)==1;s=s.replace(anchor,'run<3,1>(in,out,clocks);')
region=lambda v:v[v.index('template<int O>'):v.index('template<int A,int B> void run')]
assert region(s)==region(old)
source=p/'fp8_fma_duty_driver.cu';source.write_text(s)
cmd=['/usr/local/cuda-13.0/bin/nvcc','-O3','-gencode','arch=compute_103a,code=sm_103a','-DPORT_DRIVER=1',str(source),'-lcuda','-o',str(p/'fp8_fma_duty_driver')]
(p/'fp8_fma_duty_build_command.json').write_text(json.dumps(cmd,indent=2)+'\n')
r=subprocess.run(cmd,capture_output=True,text=True);(p/'fp8_fma_duty_build.log').write_text(r.stdout+r.stderr);r.check_returncode()
(p/'fp8_fma_duty_static_audit.json').write_text(json.dumps(dict(status='STATIC PASS; runtime required',
    variants=records,driver_sha256=hashlib.sha256((p/'fp8_fma_duty_driver').read_bytes()).hexdigest(),
    driver_source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),device_source_region_unchanged=True,
    full_fa_timing_used=False,limitations=['NOPs retain issue/scheduling cost but omit FMA source reads and reuse flags',
        'Changing duty does not identify the underlying shared physical resource']),indent=2)+'\n')
print('FP8_FMA_DUTY_STATIC_PASS',len(records))
