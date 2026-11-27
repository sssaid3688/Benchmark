#!/usr/bin/env python3
"""Prepare isolated, numerically valid LD.RED controls from the fixed FA revision."""
from pathlib import Path
import subprocess

root = Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model')
src = root / 'B300/b200_blackwell_fmha_mxfp8'
header = src / 'collective/sm100_fmha_fwd_mainloop_mxfp8_n128_pvmx.hpp'
s = header.read_text()
old = '#if defined CUTE_ARCH_TCGEN05_TMEM_STAT_ENABLED'
assert s.count(old) == 2
s = s.replace(old, '#if defined(CUTE_ARCH_TCGEN05_TMEM_STAT_ENABLED) && !defined(MXFP8_DISABLE_LDRED)')
anchor = 'using TMEM_LOAD = SM100_TMEM_LOAD_STAT_32dp32b32x;\n    #else'
assert s.count(anchor) == 1
s = s.replace(anchor, '''using TMEM_LOAD = SM100_TMEM_LOAD_STAT_32dp32b32x;
    #elif defined(MXFP8_DISABLE_LDRED) && !defined(MXFP8_PLAIN_LOAD64)
      // Matched-granularity control: the same two x32 loads, without reduction.
      // The existing four-accumulator register max below consumes all 64 values.
      using TMEM_LOAD = SM100_TMEM_LOAD_32dp32b32x;
    #else''')
header.write_text(s)
cmake = src / 'CMakeLists.txt'
s = cmake.read_text()
anchor = '    # WITH-EXP (full softmax, exp kept) + stage each SF to TMEM ONCE then reuse.'
assert s.count(anchor) == 1
addition = '''    # Valid LD.RED ablation. Same corrected pipeline, tile, MUFU policy and flags.
    foreach(LDRED_ARM IN ITEMS ldred32 load32_max load64_max)
      set(LDRED_TARGET b300_fa_${LDRED_ARM})
      cutlass_add_executable(${LDRED_TARGET} b200_blackwell_fmha.cu)
      target_link_libraries(${LDRED_TARGET} PRIVATE CUTLASS cutlass_tools_util_includes cuda nvidia-ml)
      target_include_directories(${LDRED_TARGET} PRIVATE ${CMAKE_CURRENT_SOURCE_DIR})
      target_compile_definitions(${LDRED_TARGET} PRIVATE
        ${OP6_FA4_MUFU_NO_E2RSF_DEFS}
        MXFP8_FA4_MUFU_SPLIT MXFP8_FA4_MUFU_BEGIN_PAIR=4
        MXFP8_FA4_MUFU_END_PAIR=28 MXFP8_FA4_MUFU_PERIOD=4 MXFP8_FA4_MUFU_SLOT=0
        MXFP8_NVML_ENERGY MXFP8_AB_OUTPUT_DIGEST)
      if(NOT LDRED_ARM STREQUAL "ldred32")
        target_compile_definitions(${LDRED_TARGET} PRIVATE MXFP8_DISABLE_LDRED)
      endif()
      if(LDRED_ARM STREQUAL "load64_max")
        target_compile_definitions(${LDRED_TARGET} PRIVATE MXFP8_PLAIN_LOAD64)
      endif()
      target_compile_options(${LDRED_TARGET} PRIVATE $<$<COMPILE_LANGUAGE:CUDA>:-lineinfo>)
    endforeach()

'''
s = s.replace(anchor, addition + anchor)
cmake.write_text(s)
# Host-only output checksum, after the timed run. No additional device code.
driver = src / 'b200_blackwell_fmha.cu'
s = driver.read_text()
anchor = '    // Measure elapsed runtime\n'
assert s.count(anchor) == 1
addition = '''#if defined(MXFP8_AB_OUTPUT_DIGEST)
    if (std::getenv("FA_OUTPUT_DIGEST")) {
      auto digest_buffer = [](auto const& buffer, char const* label) {
        size_t bytes = buffer.size() * sizeof(*buffer.get());
        std::vector<unsigned char> host(bytes);
        cudaError_t err = cudaMemcpy(host.data(), buffer.get(), bytes, cudaMemcpyDeviceToHost);
        if (err != cudaSuccess) { std::cerr << "Digest copy failed" << std::endl; std::exit(2); }
        uint64_t hash = 14695981039346656037ull;
        for (unsigned char b : host) { hash ^= b; hash *= 1099511628211ull; }
        std::cout << "[OUTPUT_DIGEST] " << label << " bytes=" << bytes << " fnv1a=" << hash << std::endl;
      };
      // --benchmark=false (default) uses one buffer; all controls get identical seeds.
      digest_buffer(buffers[0]->block_O, "O");
      digest_buffer(buffers[0]->block_LSE, "LSE");
    }
#endif

'''
s = s.replace(anchor, addition + anchor)
driver.write_text(s)
out = root / 'B300/experiments/ldred_model_20261127'
out.mkdir(parents=True, exist_ok=True)
(out / 'baseline_commit.txt').write_text(subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],text=True))
(out / 'experiment.patch').write_text(subprocess.check_output(['git','-C',str(root),'diff'],text=True))
print(out)
