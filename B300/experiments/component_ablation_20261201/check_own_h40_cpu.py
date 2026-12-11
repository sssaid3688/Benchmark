"""CPU fixtures only: never launches a GPU process or benchmark."""
import importlib.util
from pathlib import Path
import sqlite3
import tempfile
import run_own_h40_opportunistic as w

def main():
    q=129
    log='passed_O: 1\npassed_LSE: 1\n[FA_DIAG] O candidate_nonfinite=0 reference_nonfinite=0 first_index=1\n[FA_DIAG] LSE candidate_nonfinite=0 reference_nonfinite=0 first_index=1\nO max_diff:0.01, mean_diff:0.001\nlse max_diff:0.001, mean_diff:0.0001\n'
    log+=f'[OUTPUT_DIGEST] O bytes={40*q*128*2} fnv1a=1\n[OUTPUT_DIGEST] LSE bytes={40*q*4} fnv1a=2\n'
    assert w.check_golden(log,q)['golden']
    for bad in [log.replace('candidate_nonfinite=0','candidate_nonfinite=1',1),log.replace('passed_O: 1','passed_O: 0'),log.replace(str(40*q*128*2),str(16*q*128*2))]:
        try:w.check_golden(bad,q)
        except AssertionError:pass
        else:raise AssertionError('Bad H40 golden fixture accepted')
    events=[dict(event=n,monotonic_ns=t) for n,t in [('process_start_before',0),('process_start_after',10),('process_stop_observed',1_000_000_000),('process_wait_return',1_000_000_010)]]
    rows=[dict(query_start_ns=t,query_end_ns=t+10_000_000,gpu='90, 1500, 4000, 100, 45, 1024',foreign=[],clock_config={'value':'unchanged'}) for t in range(50_000_000,950_000_000,200_000_000)]
    a=w.process_assessment(rows,events)
    assert 'profiler_api_seconds' not in a and 'Whole profiled process' in a['telemetry_scope']
    rows[2]['foreign']=['123, tensor_freq']
    assert 'FOREIGN_GPU_PROCESS_OBSERVED_DURING_PROFILED_PROCESS' in w.process_assessment(rows,events)['labels']
    old=Path(__file__).resolve().parent.parent/'ldred_model_20261127/run_ablation.py'
    spec=importlib.util.spec_from_file_location('old_cpu_fixture',old);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    with tempfile.TemporaryDirectory(prefix='h40_cpu_fixture_',dir=Path(__file__).resolve().parent) as d:
        db=Path(d)/'fixture.sqlite';con=sqlite3.connect(db)
        con.execute('CREATE TABLE StringIds (id INTEGER,value TEXT)')
        con.execute('INSERT INTO StringIds VALUES (1,?)',('Sm100FmhaFwdKernelTmaWarpspecialized synthetic CPU fixture',))
        con.execute('CREATE TABLE CUPTI_ACTIVITY_KIND_KERNEL (start INTEGER,end INTEGER,demangledName INTEGER,gridX INTEGER,gridY INTEGER,gridZ INTEGER,blockX INTEGER,registersPerThread INTEGER,staticSharedMemory INTEGER,dynamicSharedMemory INTEGER)')
        con.executemany('INSERT INTO CUPTI_ACTIVITY_KIND_KERNEL VALUES (?,?,?,?,?,?,?,?,?,?)',[(i*20_000_000,i*20_000_000+(10_000_000 if i<10 else (i-9)*1_000_000),1,1,1,1,32,8,0,0) for i in range(12)])
        con.commit();con.close()
        times,_,_=m.kernel_times(db,2);assert times==[1.0,2.0]
        try:m.kernel_times(db,3)
        except AssertionError:pass
        else:raise AssertionError('Incorrect launch count accepted')
    print('CPU_FIXTURES_PASS: H40 size/finite/golden rejection, process scope and foreign label, exact ten warmup removal; GPU launches=0')

if __name__=='__main__':main()
