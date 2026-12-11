"""CPU-only independent v2 row_sum capture analysis; all original files retained."""
import argparse
from collections import defaultdict
import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import statistics

HERE=Path(__file__).resolve().parent
DECODER=HERE.parent/'lp_timeline_probe_cpu_v2/decode_probe.py'

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def load(path):return json.loads(Path(path).read_text())
def save(path,value):Path(path).write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')
def stats(values):
    return dict(n=len(values),mean=statistics.mean(values),median=statistics.median(values),minimum=min(values),maximum=max(values),values=values)
def decode_module():
    spec=importlib.util.spec_from_file_location('independent_rowsum_v2_decoder',DECODER)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module


def read_arm(folder,decoder):
    result_path=folder/'result.json';result=load(result_path)
    assert result['status']=='RECORDED',result_path
    worker_path=folder/'worker/result.json';sample_path=folder/'worker/probe.json'
    assert sha(worker_path)==result['worker_result_sha256']
    assert sha(sample_path)==result['probe_sha256']
    worker=load(worker_path);sample=load(sample_path)
    assert worker['status']=='PASS' and worker['post_capture_output_finite'] and worker['probe_validation']['pass']
    assert worker['identity']['decoder_sha256']==sha(DECODER)
    assert result['probe_is_last_launch_only'] and worker['probe_is_last_launch_only']
    assert worker['captured_calls']==len(result['samples_ms']) and worker['captured_calls']>=1
    times=result['samples_ms'];assert all(isinstance(v,(int,float)) and v>0 for v in times)
    assert result['best_ms']==min(times)
    assert result['shape']==sample['shape']==worker['plan']['shape']
    variant=result['variant'];mode=result['sum_mode']
    assert variant in ('off','probe') and mode in ('keep','freeze')
    assert result['arm']==variant+'_'+mode and sample['mode']==variant and sample['sum_mode']==mode
    assert worker['plan']['variant']==variant and worker['plan']['sum_mode']==mode
    decoded,validation=decoder.decode(sample);assert validation['pass'],validation
    record=dict(folder=str(folder.resolve()),arm=result['arm'],variant=variant,sum_mode=mode,shape=result['shape'],
        samples_ms=times,observed_best_main_kernel_ms=min(times),last_main_kernel_ms=times[-1],
        probe_is_last_launch_only=True,probe_not_associated_with_best_unless_last_is_best=times[-1]!=min(times),
        original_observation=result['observation'],original_eligible_for_observed_gap_comparison=result['eligible_for_observed_gap_comparison'],
        original_clean_best=result.get('clean_best'),correct_FA_claim=mode=='keep',
        identity=worker['identity'],installed=worker['installed'],gate=worker['gate'],decoder_validation=validation,
        provenance={str(path.resolve()):sha(path) for path in (result_path,worker_path,sample_path)},
        original_probe=sample,step_intervals=[],window_statistics={})
    if variant=='probe':
        assert len(decoded)==80
        for window in range(2):
            group=[]
            for offset in range(8):
                entries=decoded[(window*8+offset)*5:(window*8+offset+1)*5]
                assert [x['slot'] for x in entries]==list(range(5))
                t=[x['timestamp_ns'] for x in entries];r=t[3]-t[2];w=t[4]-t[3];total=t[4]-t[2]
                assert r>=0 and w>=0 and r+w==total
                row=dict(window='early' if window==0 else 'late',window_index=window,offset=offset,step=entries[0]['step'],
                    t0_ns=t[0],t1_ns=t[1],t2_ns=t[2],t3_ns=t[3],t4_ns=t[4],R_ns=r,W_ns=w,T_ns=total)
                record['step_intervals'].append(row);group.append(row)
            record['window_statistics']['early' if window==0 else 'late']={name:stats([x[name] for x in group]) for name in ('R_ns','W_ns','T_ns')}
    else:assert all(v==0 for v in sample['probe'])
    return record


def analyze(inputs):
    decoder=decode_module();records=[];batch_records=[]
    for root in inputs:
        assert root.is_dir(),root
        folders=sorted((f for f in root.iterdir() if f.is_dir() and f.name.split('_',1)[0].isdigit() and (f/'result.json').exists()),key=lambda f:int(f.name.split('_',1)[0]))
        assert folders,('No completed arm captures',root)
        batch=[read_arm(folder,decoder) for folder in folders]
        assert len({tuple(r['shape']) for r in batch})==1
        assert {r['arm'] for r in batch}=={'off_keep','probe_keep','probe_freeze','off_freeze'}
        assert len({r['identity']['manifest_sha256'] for r in batch})==1
        assert len({r['identity']['driver_sha256'] for r in batch})==1
        by=defaultdict(list)
        for r in batch:by[r['arm']].append(r)
        assert len({len(v) for v in by.values()})==1,'Unbalanced repeated arms; do not silently pair'
        pairs=[]
        for occurrence,(keep,freeze) in enumerate(zip(by['probe_keep'],by['probe_freeze'])):
            assert keep['original_probe']['windows']==freeze['original_probe']['windows']
            diffs=[]
            for k,f in zip(keep['step_intervals'],freeze['step_intervals']):
                assert (k['window'],k['step'])==(f['window'],f['step'])
                diff=dict(window=k['window'],step=k['step'],offset=k['offset'])
                for field in ('R_ns','W_ns','T_ns'):diff['delta_'+field]=f[field]-k[field]
                assert diff['delta_R_ns']+diff['delta_W_ns']==diff['delta_T_ns']
                diffs.append(diff)
            windows={window:{field:stats([d[field] for d in diffs if d['window']==window]) for field in ('delta_R_ns','delta_W_ns','delta_T_ns')} for window in ('early','late')}
            pairs.append(dict(occurrence=occurrence,keep_folder=keep['folder'],freeze_folder=freeze['folder'],
                delta_convention='freeze minus keep; ns',pairing='Same step position in independent last launches, not simultaneous execution or timestamp-aligned samples',
                both_original_eligible=keep['original_eligible_for_observed_gap_comparison'] and freeze['original_eligible_for_observed_gap_comparison'],
                step_differences=diffs,window_difference_statistics=windows))
        perturbations=[]
        for mode in ('keep','freeze'):
            for occurrence,(off,probe) in enumerate(zip(by['off_'+mode],by['probe_'+mode])):
                perturbations.append(dict(sum_mode=mode,occurrence=occurrence,off_folder=off['folder'],probe_folder=probe['folder'],
                    off_samples_ms=off['samples_ms'],probe_samples_ms=probe['samples_ms'],
                    off_observed_best_ms=off['observed_best_main_kernel_ms'],probe_observed_best_ms=probe['observed_best_main_kernel_ms'],
                    observed_best_probe_over_off_percent=(probe['observed_best_main_kernel_ms']/off['observed_best_main_kernel_ms']-1)*100,
                    off_last_ms=off['last_main_kernel_ms'],probe_last_ms=probe['last_main_kernel_ms'],
                    last_probe_over_off_percent=(probe['last_main_kernel_ms']/off['last_main_kernel_ms']-1)*100,
                    both_original_eligible=off['original_eligible_for_observed_gap_comparison'] and probe['original_eligible_for_observed_gap_comparison'],
                    scope='Observed independent launches, not a pure additive probe-overhead correction. Last probe sample belongs only to probe_last_ms.'))
        batch_records.append(dict(input=str(root.resolve()),shape=batch[0]['shape'],arm_count=len(batch),
            probe_row_sum_pairs=pairs,off_probe_perturbations_by_sum_mode=perturbations))
        records+=batch
    return dict(status='CPU_V2_ROWSUM_CAPTURES_ANALYZED',GPU_launches=0,decoder_sha256=sha(DECODER),analyzer_sha256=sha(__file__),
        definitions=dict(R='t3 - t2: P_published to rowsum_done_emptywait_before',W='t4 - t3: empty-wait interval',T='t4 - t2 = R + W'),
        time_unit='ns',original_files_modified=False,original_monitor_labels_retained=True,arms=records,batches=batch_records,
        limitations=['Only the designated softmax0 lane/warp and two eight-step windows are instrumented; not an SM-wide or all-step average.',
            'Each probe buffer describes the final captured launch, regardless of which launch supplies the best main-kernel duration.',
            'Keep/freeze step differences pair positions from different launches, not simultaneous observations.',
            'Both softmax groups have their steady row_sum removed, while only softmax0 is probed. Changes in W/T can reflect partner progress and pipeline interaction.',
            'Fixed-schedule NOP retains original control/stall/dependency structure. R includes probe overhead and remaining original scheduling constraints.',
            'The freeze arm changes final normalization and is not correct FA. O policy decisions are dataflow-preserved by the exact row_sum patch.',
            'Original telemetry UNKNOWN/ineligible labels are preserved and are not promoted by this analyzer.'])


def markdown(report):
    out=['# v2 row_sum 探针对照统计','',
        'R = t3−t2，W = t4−t3，T = t4−t2 = R+W，单位 ns。每个窗口为 softmax0 的连续8个指定位置；probe 只属于每臂最后一次捕获，不自动对应所测最优时延。','',
        '| S | 重复序号 | 窗口 | ΔR 平均 | ΔW 平均 | ΔT 平均 | 两臂原监控可比较 |',
        '|---:|---:|---|---:|---:|---:|---|']
    for batch in report['batches']:
        for pair in batch['probe_row_sum_pairs']:
            for window,values in pair['window_difference_statistics'].items():
                out.append(f"| {batch['shape'][2]} | {pair['occurrence']} | {window} | {values['delta_R_ns']['mean']:.3f} | {values['delta_W_ns']['mean']:.3f} | {values['delta_T_ns']['mean']:.3f} | {pair['both_original_eligible']} |")
    out+=['','Δ 均为 freeze−keep，同位置配对来自不同 launch。ΔR+ΔW=ΔT 的每个原始位置均已验证。','',
        '| S | sum 模式 | 重复序号 | off 最优 ms | probe 最优 ms | 最优值扰动 % | off 最后 ms | probe 最后 ms | 最后值扰动 % |',
        '|---:|---|---:|---:|---:|---:|---:|---:|---:|']
    for batch in report['batches']:
        for x in batch['off_probe_perturbations_by_sum_mode']:
            out.append(f"| {batch['shape'][2]} | {x['sum_mode']} | {x['occurrence']} | {x['off_observed_best_ms']:.6f} | {x['probe_observed_best_ms']:.6f} | {x['observed_best_probe_over_off_percent']:.3f} | {x['off_last_ms']:.6f} | {x['probe_last_ms']:.6f} | {x['last_probe_over_off_percent']:.3f} |")
    out+=['','上述扰动保留独立 launch 的原始数值，不据此从局部事件差中减掉某个统一开销。监控原标签、原 eligibility、80个原始时间戳和完整逐步统计均保留在 analysis.json。','',
        'freeze 同时删除两组 softmax 的稳态 row_sum，但只测 softmax0；W/T 的变化不能全部归因于本 warp 的局部计算。NOP 保留原排程，冻结 sum 会改变归一化，属于诊断分支，不能宣称正确 FA。']
    return '\n'.join(out)+'\n'


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--input',action='append',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();assert not args.output.exists()
    report=analyze(args.input);args.output.mkdir(parents=True)
    save(args.output/'analysis.json',report)
    rows=[dict(shape_S=arm['shape'][2],arm=arm['arm'],folder=arm['folder'],last_main_kernel_ms=arm['last_main_kernel_ms'],**row) for arm in report['arms'] for row in arm['step_intervals']]
    with (args.output/'step_intervals.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    (args.output/'RESULTS.md').write_text(markdown(report))
    assert all(sha(path)==digest for arm in report['arms'] for path,digest in arm['provenance'].items())
    print(json.dumps(dict(status=report['status'],GPU_launches=0,shapes=[b['shape'] for b in report['batches']],arm_count=len(report['arms']),output=str(args.output)),indent=2))


if __name__=='__main__':main()
