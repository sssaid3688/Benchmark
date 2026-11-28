"""Host-only logging improvement; explicitly load the existing audited cubins.

Keep ten warmups/ten samples. Export individual samples and each launch's
output digest; save the last full output per config for byte comparisons.
"""
from pathlib import Path
import json,hashlib,subprocess
p=Path(__file__).resolve().parent;old=(p/'fp8_overlap_probe.cu').read_text();s=old
s=s.replace('#include <cstring>','#include <cstring>\n#include <fstream>\n#include <string>')
anchor='std::vector<uint64_t> spans,group_spans[2];float max_error=0;'
assert s.count(anchor)==1;s=s.replace(anchor,'std::vector<uint64_t> spans,group_spans[2],digests,last_output;float max_error=0;')
anchor='    uint64_t start=~uint64_t(0),end=0;'
assert s.count(anchor)==1;s=s.replace(anchor,'''    uint64_t digest=1469598103934665603ull;for(auto v:got)digest=(digest^v)*1099511628211ull;
    digests.push_back(digest);last_output=got;
'''+anchor)
anchor='   std::sort(spans.begin(),spans.end());'
assert s.count(anchor)==1;s=s.replace(anchor,'   auto raw_spans=spans;\n'+anchor)
oldline=next(line for line in s.splitlines() if line.lstrip().startswith('printf("{\\"a\\":'))
newline=r'''   const char* directory=getenv("FP8_ROTATION_OUTPUT_DIR");if(!directory){fprintf(stderr,"Output directory required\n");exit(8);}
   std::string name="b"+std::to_string(B)+"_s"+std::to_string(sweep)+"_m"+std::to_string(mask)+"_n"+std::to_string(iterations)+".bin";
   std::ofstream output(std::string(directory)+"/"+name,std::ios::binary);
   output.write(reinterpret_cast<const char*>(last_output.data()),last_output.size()*sizeof(uint64_t));
   if(!output){fprintf(stderr,"Output dump failed\n");exit(9);}output.close();
   printf("{\"a\":%d,\"b\":%d,\"sweep\":%d,\"mask\":%d,\"iterations\":%d,\"min_cycles\":%llu,\"median_cycles\":%llu,\"a_min\":%llu,\"b_min\":%llu,\"max_abs_error\":%.9g,\"output_file\":\"%s\"",A,B,sweep,mask,iterations,(unsigned long long)spans[0],(unsigned long long)spans[5],(unsigned long long)minimum(group_spans[0]),(unsigned long long)minimum(group_spans[1]),max_error,name.c_str());
   auto print_array=[](const char* label,const std::vector<uint64_t>& v){printf(",\"%s\":[",label);for(size_t i=0;i<v.size();i++)printf("%s%llu",i?",":"",(unsigned long long)v[i]);printf("]");};
   print_array("samples",raw_spans);print_array("a_samples",group_spans[0]);print_array("b_samples",group_spans[1]);print_array("launch_output_digests",digests);printf("}\n");fflush(stdout);'''
s=s.replace(oldline,newline)
# Only CPU code and includes change; the CUDA function definitions are exact.
region=lambda v:v[v.index('template<int O>'):v.index('template<int A,int B> void run')]
assert region(old)==region(s)
source=p/'fp8_c_rotation_driver.cu';source.write_text(s)
cmd=['/usr/local/cuda-13.0/bin/nvcc','-O3','-gencode','arch=compute_103a,code=sm_103a','-DPORT_DRIVER=1',str(source),'-lcuda','-o',str(p/'fp8_c_rotation_driver')]
(p/'fp8_c_rotation_driver_build_command.json').write_text(json.dumps(cmd,indent=2)+'\n')
r=subprocess.run(cmd,capture_output=True,text=True);(p/'fp8_c_rotation_driver_build.log').write_text(r.stdout+r.stderr);r.check_returncode()
(p/'fp8_c_rotation_driver_audit.json').write_text(json.dumps(dict(status='BUILD PASS; runtime validation required',
    driver_sha256=hashlib.sha256((p/'fp8_c_rotation_driver').read_bytes()).hexdigest(),
    source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),device_source_region_unchanged=True,
    loaded_device_code='Explicit cuModuleLoad of supplied audited cubin; no rebuild of calibration kernel',
    warmups_per_config=10,samples_per_config=10,full_output_dump='Last launch per config; every launch still checked against golden',
    timing_window_unchanged=True),indent=2)+'\n')
print('FP8_C_ROTATION_COMMON_HOST_READY')
