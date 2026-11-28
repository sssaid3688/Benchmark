#include <cuda.h>
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <set>
#include <string>
#include <vector>
static void ck(CUresult r){if(r!=CUDA_SUCCESS){const char* s;cuGetErrorString(r,&s);fprintf(stderr,"CUDA %s\n",s);exit(1);}}
static uint64_t digest(const void* v,size_t n){auto p=(const unsigned char*)v;uint64_t h=14695981039346656037ull;while(n--){h^=*p++;h*=1099511628211ull;}return h;}
int main(int argc,char** argv){
  if(argc!=4)return 2; int marker=std::atoi(argv[3]); if(marker < -1 || marker > 1)return 2;
  ck(cuInit(0));CUdevice dev;ck(cuDeviceGet(&dev,0));CUcontext ctx;ck(cuDevicePrimaryCtxRetain(&ctx,dev));ck(cuCtxSetCurrent(ctx));
  CUmodule mod;ck(cuModuleLoad(&mod,argv[1]));CUfunction fn;ck(cuModuleGetFunction(&fn,mod,"scheduler_clock_trace"));
  ck(cuFuncSetAttribute(fn,CU_FUNC_ATTRIBUTE_MAX_DYNAMIC_SHARED_SIZE_BYTES,179632));
  int regs,local;ck(cuFuncGetAttribute(&regs,CU_FUNC_ATTRIBUTE_NUM_REGS,fn));ck(cuFuncGetAttribute(&local,CU_FUNC_ATTRIBUTE_LOCAL_SIZE_BYTES,fn));if(regs!=78||local!=0)return 3;
  constexpr size_t words=512*34,bytes=words*8;CUdeviceptr out;ck(cuMemAlloc(&out,bytes));std::vector<uint64_t> host(words);
  std::vector<unsigned> masks={1,16,256,4096,0x11,0x101,0x1001,0x110,0x1100,0x111,0x1110,0x1111,3};
  for(int sweep=0;sweep<2;sweep++){
    if(sweep)std::reverse(masks.begin(),masks.end());
    for(unsigned mask:masks){
      std::string path=std::string(argv[2])+"/s"+std::to_string(sweep)+"_m"+std::to_string(mask)+".bin";
      std::ifstream exists(path);if(exists.good())return 4;
      std::ofstream output(path,std::ios::binary);std::array<uint64_t,20> hashes{};
      for(int rep=0;rep<20;rep++){
        ck(cuMemsetD8(out,0,bytes));void* args[]={&out,&mask};ck(cuLaunchKernel(fn,1,1,1,512,1,1,179632,nullptr,args,nullptr));ck(cuCtxSynchronize());ck(cuMemcpyDtoH(host.data(),out,bytes));
        std::set<unsigned> ids;unsigned firstsm=unsigned(host[0]>>32);std::array<unsigned,16> warps{};
        for(int t=0;t<512;t++){
          auto v=host.data()+34*t;unsigned wid=unsigned(v[0]),sm=unsigned(v[0]>>32),active=unsigned(v[1]),tid=unsigned(v[1]>>32);
          unsigned expected=mask&(1u<<(t/32));unsigned expected_tag=(expected && marker>=0)?unsigned(marker):unsigned(t); if(sm!=firstsm||active!=expected||tid!=expected_tag){fprintf(stderr,"TAG_MISMATCH t=%d got=%u expected=%u active=%u\n",t,tid,expected_tag,active);return 5;}
          if(t%32==0){warps[t/32]=wid;ids.insert(wid);}else if(wid!=warps[t/32])return 6;
          for(int k=0;k<32;k++){
            if(!expected){if(v[2+k])return 7;}
            else if(v[2+k]==0||(k&&v[2+k]<=v[1+k]))return 8;
            if(t%32&&v[2+k]!=host[34*(t/32*32)+2+k])return 9;
          }
        }
        if(ids.size()!=16)return 10;
        for(int w=0;w<16;w++)if(warps[w]%4!=warps[w%4]%4)return 11;
        hashes[rep]=digest(host.data(),bytes);output.write((const char*)host.data(),bytes);
      }
      output.close();if(!output)return 12;
      printf("{\"sweep\":%d,\"mask\":%u,\"file\":\"%s\",\"warmups\":10,\"samples\":10,\"digests\":[",sweep,mask,path.c_str());
      for(int i=0;i<20;i++)printf("%s%llu",i?",":"",(unsigned long long)hashes[i]);printf("],\"pass\":true}\n");fflush(stdout);
    }
  }
  ck(cuMemFree(out));ck(cuModuleUnload(mod));ck(cuDevicePrimaryCtxRelease(dev));
}
