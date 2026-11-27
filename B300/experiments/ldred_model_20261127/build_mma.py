#!/usr/bin/env python3
"""Compile the independent probe for the architecture-specific target only."""
from pathlib import Path
import subprocess
root=Path(__file__).resolve().parent
cmd=['/usr/local/cuda/bin/nvcc','-std=c++17','-gencode','arch=compute_103a,code=sm_103a',
     '-O3','-lineinfo','--expt-relaxed-constexpr',
     '-I/workspace/oyhj/Bench/Benchmark_b300_ldred_model/cutlass/include',
     str(root/'mma_microbench.cu'),'-o',str(root/'mma_microbench')]
with (root/'mma_build.log').open('w') as log:subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,check=True)
