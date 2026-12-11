"""Unchanged LP driver with host capture events and sampled resident-context gap."""
import argparse
import json
from pathlib import Path
import runpy
import sys
import time
from idle_resident_monitor import start_gap_ready

def main():
    p=argparse.ArgumentParser();p.add_argument('--driver',type=Path,required=True)
    p.add_argument('--events',type=Path,required=True);p.add_argument('--telemetry',type=Path,required=True)
    p.add_argument('--gap-timeout',type=float,default=60)
    args,remaining=p.parse_known_args();assert '--run' in remaining and not args.events.exists()
    ns=runpy.run_path(str(args.driver),run_name='lpfa4_resident_host_only')
    import torch
    original=torch.cuda.cudart
    def event(name):
        with args.events.open('a') as output:output.write(json.dumps(dict(event=name,monotonic_ns=time.monotonic_ns(),unix_ns=time.time_ns()))+'\n')
    class Proxy:
        def __init__(self,runtime):self.runtime=runtime
        def __getattr__(self,name):return getattr(self.runtime,name)
        def cudaProfilerStart(self):
            began=time.monotonic()
            while True:
                try:ready=start_gap_ready(json.loads(args.telemetry.read_text()))
                except (FileNotFoundError,json.JSONDecodeError):ready=False
                if ready:break
                if time.monotonic()-began>args.gap_timeout:raise RuntimeError('No sampled idle gap before capture')
                time.sleep(.1)
            event('capture_start_before');result=self.runtime.cudaProfilerStart();event('capture_start_after');return result
        def cudaProfilerStop(self):
            event('capture_stop_before');result=self.runtime.cudaProfilerStop();event('capture_stop_after');return result
    torch.cuda.cudart=lambda:Proxy(original());sys.argv=[str(args.driver)]+remaining
    try:ns['main']()
    finally:torch.cuda.cudart=original

if __name__=='__main__':main()
