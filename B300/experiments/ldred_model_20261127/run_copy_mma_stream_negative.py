from pathlib import Path
import json,hashlib,shutil,re,sys
from run_ablation import OUT,BIN,monitored_run,next_attempt
stem='copy_mma_stream'+('_ordered' if len(sys.argv)>1 and sys.argv[1]=='ordered' else '')+'_negative'
audit=json.loads((OUT/(stem+'_audit.json')).read_text())
src=OUT/stem;dst=BIN/('b300_fa_'+stem)
assert hashlib.sha256(src.read_bytes()).hexdigest()==audit['negative_sha256']
shutil.copy2(src,dst);assert hashlib.sha256(dst.read_bytes()).hexdigest()==audit['negative_sha256']
prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
try:
    monitored_run([str(dst),'negative'],prefix,timeout=45)
except RuntimeError as e:
    assert 'return code 4;' in str(e),str(e)
else:
    raise AssertionError('Expected host golden rejection, not success/timeout')
log=prefix.with_suffix('.log').read_text()
m=re.search(r'BAD COPY mode2 tiles1 rank0 t0 errors(\d+) words(\d+) expected(\d+) FIRST_ACCUM (\S+) EXPECTED_ACCUM (\S+)',log)
assert m and tuple(map(int,m.group(1,2,3)))==(32,32,32)
actual,expected=map(float,m.group(4,5));assert expected==768 and abs(actual-expected)>767
telemetry=[json.loads(s) for s in prefix.with_suffix('.telemetry.jsonl').read_text().splitlines()]
assert telemetry and all(not r['foreign'] for r in telemetry)
result=dict(status='PASS expected negative-control rejection',host_exit=4,
    missing_copy_words_first_lane=32,first_accumulator=actual,correct_accumulator=expected,
    numerical_dependency_is_live=True,only_two_CP_predicates_disabled=True,
    timing_not_used=True,runtime_sha256=audit['negative_sha256'])
prefix.with_suffix('.results.json').write_text(json.dumps(result,indent=2))
print('COPY_MMA_LIVE_DEPENDENCY_PASS',actual,'!=',expected)
