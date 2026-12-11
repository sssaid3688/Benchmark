"""Reclassify recorded host telemetry only; no GPU calls or NSYS rerun."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

from run_lp_perf_opportunistic import classify


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('batch_dir',type=Path,nargs='+')
    a=p.parse_args()
    for directory in a.batch_dir:
        result_path=directory/'result.json'
        status_path=directory/'status.json'
        result=json.loads(result_path.read_text())
        status=json.loads(status_path.read_text())
        assert result['status']=='SHORT_BATCH_RECORDED' and status['status']=='SHORT_BATCH_RECORDED'
        if result['assessment'].get('schema_version')==2:
            print(json.dumps(dict(path=str(directory),status='ALREADY_SCHEMA_V2')))
            continue
        samples=[json.loads(x) for x in (directory/'telemetry.jsonl').read_text().splitlines()]
        events=[json.loads(x) for x in (directory/'capture_events.jsonl').read_text().splitlines()]
        assessment=classify(samples,events)
        assert assessment.get('capture_seconds',0)>0,'Do not replace result with missing/invalid boundaries'
        for path in (result_path,status_path):
            backup=path.with_name(path.stem+'.before_capture_window_fix.json')
            assert not backup.exists(),'Prior backup exists: review before reprocessing'
            shutil.copyfile(path,backup)
        result['assessment']=assessment
        result['assessment_revision']=dict(
            reason='Exclude profiler Start/Stop overhead; separate boundary queries, active-util clocks and configuration changes',
            classifier_sha256=sha(Path(__file__).with_name('run_lp_perf_opportunistic.py')),
            telemetry_sha256=sha(directory/'telemetry.jsonl'),events_sha256=sha(directory/'capture_events.jsonl'),
            GPU_rerun=False, kernel_durations_unchanged=True)
        status['result']=result
        for path,data in ((result_path,result),(status_path,status)):
            temporary=path.with_suffix('.reclassify.tmp')
            temporary.write_text(json.dumps(data,indent=2)+'\n')
            temporary.replace(path)
        print(json.dumps(dict(path=str(directory),best_ms=result['best_ms'],best_tflops=result['best_tflops'],assessment=assessment),indent=2))


if __name__=='__main__':main()
