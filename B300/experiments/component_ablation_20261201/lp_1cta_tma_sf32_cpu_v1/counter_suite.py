"""Serial, resumable collection of predefined ordinary counter cases."""
import json, subprocess, sys
from pathlib import Path
H=Path(__file__).resolve().parent
cases=[(ts,s,p,t) for ts in (0,1) for s in (1,4) for p,t in ((1,0),(1,1),(256,1))]
for ts,s,p,t in cases:
    name=f'counter_{"ts" if ts else "ss"}_s{s}_{"tma" if t else "resident"}_p{p}_v1'
    out=H/name
    if (out/'result.json').exists():
        r=json.loads((out/'result.json').read_text())
        assert r['status']=='PASS_TMA_SUPPLY_COUNTER'
        assert r['actual_function_bytes_match']
        print('ALREADY_RECORDED',name,flush=True)
        continue
    assert not out.exists(),f'Incomplete run retained: {out}'
    subprocess.run([sys.executable,str(H/'counter.py'),'--run','--ts',str(ts),'--stages',str(s),'--pool',str(p),'--tma',str(t),'--out-dir',name],cwd=H,check=True)
print('COMPLETE_12_PREDEFINED_COUNTER_CASES',flush=True)
