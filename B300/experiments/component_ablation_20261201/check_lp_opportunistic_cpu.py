"""CPU fake-event checks only; does not run an LP kernel or query NVML."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import runpy
import sys
import tempfile
import types

P=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('opportunistic',P/'run_lp_perf_opportunistic.py')
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
def sample(t,foreign=(),clock='2032',util=100,config='2032,3996,1100'):
    return dict(query_start_ns=int(t*1e9),query_end_ns=int((t+.01)*1e9),foreign=list(foreign),
                gpu=f'{util},{clock},3996,800,60,10000',clock_config={'value':config})
events=[dict(event=name,monotonic_ns=int(t*1e9)) for name,t in
        [('capture_start_before',.8),('capture_start_after',1),('capture_stop_before',2),('capture_stop_after',5)]]
clean=[sample(.1,['preparation_foreign']),sample(3,['stop_api_foreign'],clock='800',util=0)]+[sample(t) for t in (1,1.2,1.4,1.6,1.8,1.99)]
clean_result=mod.classify(clean,events)
assert clean_result['labels']==['NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_EXECUTION_WINDOW','CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES']
assert clean_result['capture_seconds']==1 and clean_result['profiler_api_seconds']['stop']==3
assert clean_result['raw_execution_window_clocks']['SM_MHz_range']==[2032,2032]
assert 'FOREIGN_GPU_PROCESS_OBSERVED_DURING_CAPTURE' in mod.classify(clean+[sample(1.5,['foreign'])],events)['labels']
runtime_changed=mod.classify(clean+[sample(1.5,clock='1200')],events)
assert runtime_changed['runtime_SM_variation_observed'] and runtime_changed['configured_clock_power_stable_observed']
assert not any('CHANGED' in label for label in runtime_changed['labels'])
assert 'CONFIGURED_CLOCK_OR_POWER_LIMIT_CHANGED_DURING_CAPTURE' in mod.classify(clean+[sample(1.5,config='1200,3996,1100')],events)['labels']
inactive=mod.classify(clean+[sample(1.5,clock='800',util=0)],events)
assert inactive['raw_execution_window_clocks']['SM_MHz_range']==[800,2032]
assert inactive['active_util_ge50_clocks']['SM_MHz_range']==[2032,2032]
crossing=mod.classify(clean+[sample(1.995,['edge_foreign'],clock='800',util=0)],events)
assert crossing['foreign']==[] and crossing['boundary_query_foreign']==['edge_foreign']
assert 'MONITOR_COVERAGE_INSUFFICIENT' in mod.classify([sample(1)],events)['labels']

with tempfile.TemporaryDirectory() as directory:
    root=Path(directory);driver=root/'fake_driver.py';eventfile=root/'events.jsonl'
    driver.write_text('def main():\n import torch\n r=torch.cuda.cudart()\n r.cudaProfilerStart()\n r.cudaProfilerStop()\n')
    called=[]
    fake_runtime=types.SimpleNamespace(cudaProfilerStart=lambda:called.append('start') or 0,
                                       cudaProfilerStop=lambda:called.append('stop') or 0)
    original=lambda:fake_runtime
    fake_torch=types.SimpleNamespace(cuda=types.SimpleNamespace(cudart=original))
    fake_ablation=types.SimpleNamespace(gpu_state=lambda *a:dict(foreign=[],gpu='0,2032,3996',apps=[]))
    previous={name:sys.modules.get(name) for name in ['torch','run_ablation']};argv=sys.argv[:]
    try:
        sys.modules['torch']=fake_torch;sys.modules['run_ablation']=fake_ablation
        sys.argv=['lp_capture_hook.py','--driver',str(driver),'--events',str(eventfile),'--old-dir',str(root),'--run']
        runpy.run_path(str(P/'lp_capture_hook.py'),run_name='__main__')
        assert called==['start','stop'] and fake_torch.cuda.cudart is original
        kinds=[json.loads(x)['event'] for x in eventfile.read_text().splitlines()]
        assert kinds==['capture_gap_check','capture_start_before','capture_start_after','capture_stop_before','capture_stop_after']
    finally:
        sys.argv=argv
        for name,value in previous.items():
            if value is None:sys.modules.pop(name,None)
            else:sys.modules[name]=value
print('PASS: preparation/API overhead excluded; boundary queries separate; runtime SM and configured clocks distinguished; active-util clocks separated; capture foreign/gaps labelled; API proxy forwards/restores; no GPU/NVML')
