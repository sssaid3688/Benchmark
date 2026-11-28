"""Host-only batching with independent outputs; keep complete device code identical."""
from pathlib import Path
import hashlib,json,re,subprocess
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
old=json.loads((p/'mma_grid_scale_static_audit.json').read_text());base=json.loads((p/'mma_grid_scale_plan.json').read_text())
src=(p/'mma_grid_scale.cu').read_text()
src=src.replace('int rounds=smoke?2:32;','int rounds=smoke?2:512;')
src=src.replace('std::vector<int>{1,8,37,74}','std::vector<int>{1,74}').replace('std::vector<int>{64,128,256,512}','std::vector<int>{512}')
for oldtext,newtext in [('74ull*65536*4','20ull*74*65536*4'),('74ull*rounds*4*8','20ull*74*rounds*4*8'),('148*6*4','20ull*148*6*4')]:
    assert src.count(oldtext)==1;src=src.replace(oldtext,newtext)
oldloop='''     for(int rep=0;rep<(smoke?1:20);rep++){
       ck(cudaMemset(output,0xff,values.size()*4));ck(cudaMemset(times,0,stamps.size()*8));ck(cudaMemset(meta,0xff,ids.size()*4));
       ck(cudaLaunchKernelEx(&cfg,mma_grid_scale,output,times,meta,rounds,tiles));ck(cudaDeviceSynchronize());
       ck(cudaMemcpy(values.data(),output,values.size()*4,cudaMemcpyDeviceToHost));
       ck(cudaMemcpy(stamps.data(),times,stamps.size()*8,cudaMemcpyDeviceToHost));ck(cudaMemcpy(ids.data(),meta,ids.size()*4,cudaMemcpyDeviceToHost));'''
newloop='''     int total=smoke?1:20;
     ck(cudaMemset(output,0xff,total*values.size()*4));ck(cudaMemset(times,0,total*stamps.size()*8));ck(cudaMemset(meta,0xff,total*ids.size()*4));
     // Enqueue all 20 independent launches before any host readback. Ten warmups,
     // ten measured launches; each has its own output, timestamps and metadata.
     for(int rep=0;rep<total;rep++)ck(cudaLaunchKernelEx(&cfg,mma_grid_scale,output+rep*values.size(),times+rep*stamps.size(),meta+rep*ids.size(),rounds,tiles));
     ck(cudaDeviceSynchronize());
     for(int rep=0;rep<total;rep++){
       ck(cudaMemcpy(values.data(),output+rep*values.size(),values.size()*4,cudaMemcpyDeviceToHost));
       ck(cudaMemcpy(stamps.data(),times+rep*stamps.size(),stamps.size()*8,cudaMemcpyDeviceToHost));ck(cudaMemcpy(ids.data(),meta+rep*ids.size(),ids.size()*4,cudaMemcpyDeviceToHost));'''
assert src.count(oldloop)==1;src=src.replace(oldloop,newloop)
f=p/'mma_grid_sustained.cu';assert not f.exists();f.write_text(src)
cmd=[str(f) if x==str(p/'mma_grid_scale.cu') else str(p/'mma_grid_sustained') if x==str(p/'mma_grid_scale') else x for x in base['build_command']]
plan=dict(status='FROZEN BEFORE SUSTAINED DATA',rounds=512,clusters=[1,74],tiles=[512],sweeps=2,warmups=10,samples=10,
          host_policy='Enqueue20independentkernelswithdisjointoutputsbeforereadback',expected_output=33554432,
          reason='4096-round accumulation failed golden at67108864vs268435456; rejected, no timing used. Independent reset between kernels prevents that large cumulative range.',
          prior_prediction_cycles=262481,prospective_tolerance_cycles=256,same_device_code_required=True,
          limits=['Compare complete windows against prior prediction; no new pure-slope fit.',
                  'Do not infer physical accumulation precision from one rejected long-accumulation output.',
                  'Same device binary across cluster counts; longer duration and host batching are common conditions.'],build_command=cmd)
(p/'mma_grid_sustained_plan.json').write_text(json.dumps(plan,indent=2)+'\n')
r=subprocess.run(cmd,capture_output=True,text=True);(p/'mma_grid_sustained_build.log').write_text(r.stdout+r.stderr);assert r.returncode==0,r.stderr
dump='/usr/local/cuda-13.0/bin/cuobjdump';b=p/'mma_grid_sustained'
sass=subprocess.check_output([dump,'--dump-sass',str(b)],text=True);(p/'mma_grid_sustained.sass').write_text(sass)
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
xs=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,sass)]
assert xs==old['full_machine_words'] and sass.count('Function :')==1
assert '.entry' not in subprocess.check_output([dump,'--dump-ptx',str(b)],text=True)
a=dict(status='STATIC PASS; all device words identical',executable_sha256=sha(b.read_bytes()),source_sha256=sha(f.read_bytes()),
       same_device_instruction_count=len(xs),only_host_selected_rounds_and_configurations_changed=True,
       host_enqueue_policy_changed=True,disjoint_all20_launch_outputs=True,parent_executable_sha256=old['executable_sha256'],no_PTX_fallback=True)
(p/'mma_grid_sustained_static_audit.json').write_text(json.dumps(a,indent=2)+'\n');print('SUSTAINED_IDENTICAL_DEVICE_WORDS',len(xs),flush=True)
