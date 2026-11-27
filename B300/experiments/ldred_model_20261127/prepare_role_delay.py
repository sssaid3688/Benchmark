from pathlib import Path
import shutil
root=Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model')
src=root/'B300/b200_blackwell_fmha_mxfp8'
exp=root/'B300/experiments/ldred_model_20261127'
shutil.copy2(exp/'role_delay_probe.hpp',src/'role_delay_probe.hpp')
f=src/'collective/sm100_fmha_fwd_mainloop_mxfp8_n128_pvmx.hpp';s=f.read_text()
assert 'mxfp8_role_delay' not in s
s=s.replace('namespace cutlass::fmha::collective {','#include "../role_delay_probe.hpp"\n\nnamespace cutlass::fmha::collective {',1)
a='      MXFP8_TL_QK(k, 1);';assert s.count(a)==1
s=s.replace(a,a+'\n#if defined(MXFP8_ROLE_DELAY_PROBE)\n      mxfp8_role_delay(1);  // MMA controller, after K is ready\n#endif')
a='    MXFP8_TL_SM(stage, timeline_tile, 1);  // S-ready wait end';assert s.count(a)==1
s=s.replace(a,a+'\n#if defined(MXFP8_ROLE_DELAY_PROBE)\n    mxfp8_role_delay(2);  // both softmax groups, after S is ready\n#endif')
a='      pipeline_o.consumer_wait(pipeline_o_consumer_state);\n#if defined(MXFP8_2SM_BEACON)';assert s.count(a)==1
s=s.replace(a,'      pipeline_o.consumer_wait(pipeline_o_consumer_state);\n#if defined(MXFP8_ROLE_DELAY_PROBE)\n      mxfp8_role_delay(3);  // correction, after O is ready\n#endif\n#if defined(MXFP8_2SM_BEACON)')
f.write_text(s)
f=src/'b200_blackwell_fmha.cu';s=f.read_text();a='  options.parse(argc, args);';assert s.count(a)==1
s=s.replace(a,a+r'''
#if defined(MXFP8_ROLE_DELAY_PROBE)
  unsigned cfg[2] = {0,0};
  if (char const* v=std::getenv("FA_DELAY_ROLE")) cfg[0]=unsigned(std::strtoul(v,nullptr,10));
  if (char const* v=std::getenv("FA_DELAY_CYCLES")) cfg[1]=unsigned(std::strtoul(v,nullptr,10));
  if (cfg[0]>3 || cfg[1]>65536) { std::cerr<<"Invalid delay configuration"<<std::endl; return 2; }
  cudaError_t delay_error=cudaMemcpyToSymbol(g_mxfp8_delay_cfg,cfg,sizeof(cfg));
  if (delay_error!=cudaSuccess) { std::cerr<<cudaGetErrorString(delay_error)<<std::endl; return 2; }
  std::cout<<"[ROLE_DELAY] role="<<cfg[0]<<" cycles="<<cfg[1]<<std::endl;
#endif
''');f.write_text(s)
f=src/'CMakeLists.txt';s=f.read_text();a='    # WITH-EXP (full softmax, exp kept) + stage each SF to TMEM ONCE then reuse.';assert s.count(a)==1
s=s.replace(a,'''    cutlass_add_executable(b300_fa_role_delay b200_blackwell_fmha.cu)
    target_link_libraries(b300_fa_role_delay PRIVATE CUTLASS cutlass_tools_util_includes cuda nvidia-ml)
    target_include_directories(b300_fa_role_delay PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
    target_compile_definitions(b300_fa_role_delay PRIVATE
      ${OP6_FA4_MUFU_NO_E2RSF_DEFS}
      MXFP8_FA4_MUFU_SPLIT MXFP8_FA4_MUFU_BEGIN_PAIR=4
      MXFP8_FA4_MUFU_END_PAIR=28 MXFP8_FA4_MUFU_PERIOD=4 MXFP8_FA4_MUFU_SLOT=0
      MXFP8_NVML_ENERGY MXFP8_AB_OUTPUT_DIGEST MXFP8_ROLE_DELAY_PROBE)
    target_compile_options(b300_fa_role_delay PRIVATE $<$<COMPILE_LANGUAGE:CUDA>:-lineinfo>)

'''+a);f.write_text(s)
print('Prepared role delay probe')
