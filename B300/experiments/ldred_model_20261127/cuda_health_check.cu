#include <cuda_runtime.h>
#include <cstdio>
static bool step(cudaError_t e,const char* name){printf("%s: %d %s\n",name,int(e),cudaGetErrorString(e));fflush(stdout);return e==cudaSuccess;}
int main(){
  int count=0; if(!step(cudaGetDeviceCount(&count),"device_count"))return 1;
  printf("count=%d\n",count);fflush(stdout);if(count!=1)return 2;
  void* ptr=nullptr;if(!step(cudaMalloc(&ptr,256),"malloc_256"))return 3;
  if(!step(cudaMemset(ptr,0,256),"memset_256"))return 4;
  unsigned char out[256];if(!step(cudaMemcpy(out,ptr,256,cudaMemcpyDeviceToHost),"copy_back"))return 5;
  for(auto x:out)if(x!=0)return 6;
  if(!step(cudaFree(ptr),"free"))return 7;
  if(!step(cudaDeviceReset(),"reset_own_runtime_context"))return 8;
  puts("HEALTH_MEMORY_PASS");return 0;
}
