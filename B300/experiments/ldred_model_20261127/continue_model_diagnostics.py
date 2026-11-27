#!/usr/bin/env python3
"""Do not race calibration: start FA diagnostics only after validated MMA fits."""
import subprocess,time
from pathlib import Path
root=Path(__file__).resolve().parent
while not list(root.glob('mma_microbench_try*.fit.json')):
 time.sleep(10)
subprocess.run(['python3',str(root/'run_model_diagnostics.py')],check=True)
