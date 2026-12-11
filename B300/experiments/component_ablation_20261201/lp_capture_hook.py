"""Host-only profiler API boundary hook; leaves the gated LP driver unchanged."""
import argparse
import json
import os
from pathlib import Path
import runpy
import sys
import time

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--driver', type=Path, required=True)
    p.add_argument('--events', type=Path, required=True)
    p.add_argument('--old-dir', type=Path, required=True)
    p.add_argument('--gap-timeout', type=float, default=60)
    args, remaining = p.parse_known_args()
    assert '--run' in remaining and not args.events.exists()
    sys.path.insert(0, str(args.old_dir))
    from run_ablation import gpu_state
    ns = runpy.run_path(str(args.driver), run_name='lpfa4_host_capture_only')
    import torch
    original = torch.cuda.cudart
    known = {}
    def emit(kind, **values):
        with args.events.open('a') as f:
            f.write(json.dumps(dict(event=kind, monotonic_ns=time.monotonic_ns(), unix_ns=time.time_ns(), **values))+'\n')
    class Proxy:
        def __init__(self, runtime): self.runtime = runtime
        def __getattr__(self, name): return getattr(self.runtime, name)
        def cudaProfilerStart(self):
            began = time.monotonic()
            while True:
                state = gpu_state(os.getpid(), known)
                emit('capture_gap_check', state=state)
                if not state['foreign'] and int(state['gpu'].split(',')[0]) <= 5: break
                if time.monotonic()-began >= args.gap_timeout:
                    raise RuntimeError('No capture-start gap; no measured batch launched')
                time.sleep(0.1)
            emit('capture_start_before')
            result = self.runtime.cudaProfilerStart()
            emit('capture_start_after', api_result=str(result))
            return result
        def cudaProfilerStop(self):
            emit('capture_stop_before')
            result = self.runtime.cudaProfilerStop()
            emit('capture_stop_after', api_result=str(result))
            return result
    torch.cuda.cudart = lambda: Proxy(original())
    sys.argv = [str(args.driver)] + remaining
    try: ns['main']()
    finally: torch.cuda.cudart = original

if __name__ == '__main__': main()
