"""Verify the two-shape experiment and archive all evidence without relabeling raw runs."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tarfile

H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P))
from extract_lp_ncu_cubin import extract
from prepare_recompiled_corr_policy import parse_sections,encode
from run_combo_counters import OPS,INST
ARMS=('control','defer_qk0_wait')
TC='sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'
TM='sm__mem_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def num(x):return float(x.replace(',',''))
def integer(x):return int(x.replace(',',''))
def save(p,x):p.write_text(json.dumps(x,indent=2)+'\n')

def main():
    gate=json.loads((H/'smoke_v1/gate.json').read_text())
    assert gate['status']=='PASS_NATIVE_WAIT_ALL_SHAPES_AND_STATIC_GATE' and len(gate['workers'])==30
    assert gate['provenance']['driver_sha256']==sha(H/'run.py')=='1e03318654454c4d3d86325c353bd163b6e5ed52653814fa2e82037b2c670ee3'
    assert json.loads((H/'static_review.json').read_text())['status']=='PASS_NATIVE_WAIT_STATIC_AUDIT'
    assert json.loads((H/'suite_v1.json').read_text())['status']=='ALL_TEN_JOBS_COMPLETE_REVIEW_ELIGIBILITY'
    observations=json.loads((H/'observation_review.json').read_text())
    obs={r['directory']:r for r in observations['rows']}
    rows=[]
    for f in sorted((H/'smoke_v1').glob('*/result.json'))+sorted(H.glob('*/result.json')):
        r=json.loads(f.read_text());assert r['status'].startswith('PASS_NATIVE_WAIT_') and r['provenance']==gate['provenance']
        w=f.parent/'worker';assert sha(w/'run.json')==r['worker_json_sha256']
        assert r['finite'] and r['repeat_bitwise_equal'] and r['control_bitwise_equal'] and r['correct_FA_math_preserved']
        if r['phase']=='smoke':assert r['against_original_bf16_FP32_golden']['pass']
        raw,_=extract((w/'selected.o').read_bytes());assert raw==(w/'selected.cubin').read_bytes()
        assert hashlib.sha256(raw).hexdigest()==r['selected_cubin_sha256'] and sha(w/'selected.o')==r['selected_object_sha256']
        words=encode(parse_sections((w/'selected.sass').read_text())[r['function']])
        assert hashlib.sha256(words).hexdigest()==r['function_sha256'] and raw.count(words)==1
        admitted=r['eligible']
        if r['phase']!='smoke':
            assert r['compiled_cubin_sha256']==gate['compiled_cubin_sha256'][r['arm']]['8193']
            review=obs[f.parent.name];assert review['result_sha256']==sha(f);admitted=review['admitted']
            if review['status']!='ORIGINAL_PASS':
                assert sha(w/'run.json')==review['worker_sha256'] and sha(f.parent/'profile/telemetry.jsonl')==review['telemetry_sha256']
        if 'ncu_report' in r:
            report=Path(r['ncu_report']);assert sha(report)==r['report_sha256'] and report.read_bytes().count(words)==1
            assert r['actual_full_function_bytes_match'] and r['selected_source_matches']
        if 'sqlite_sha256' in r:
            db=f.parent/'profile/capture.sqlite';assert sha(db)==r['sqlite_sha256']
            with sqlite3.connect(f'file:{db.as_posix()}?mode=ro',uri=True) as con:
                records=con.execute('select start,end,gridX,blockX,dynamicSharedMemory from CUPTI_ACTIVITY_KIND_KERNEL order by start').fetchall()
            assert len(records)==2 and all(x[2:]==(148,512,190464) for x in records)
            assert [(x[1]-x[0])/1e6 for x in records]==r['samples_ms'] and r['warmup']==10
        rows.append(dict(directory=f.parent.name,path=str(f),sha256=sha(f),admitted=admitted,result=r))
    assert len(rows)==40
    for r in gate['workers']:assert sha(Path(r['path']))==r['sha256']
    comparisons=[]
    for q in (170100,510300):
        c=40*((q+255)//256);n=(q+127)//128;w=c*n
        pair={a:next(x['result'] for x in rows if x['directory']==f'counters_{a}_{q}_v1' and x['admitted']) for a in ARMS}
        perf={a:next(x['result'] for x in rows if x['directory']==f'perf_{a}_{q}_v1' and x['admitted']) for a in ARMS}
        for r in pair.values():
            assert integer(r['metrics'][OPS])==4*w*256*128*128 and integer(r['metrics'][INST])==16*w
            assert r['observation']['configured_clock_power']==['2032, 3996, 1100.00']
        a,b=[pair[x] for x in ARMS]
        assert a['raw_reads']==b['raw_reads'] and a['raw_writes']==b['raw_writes']
        best={a:min(r['samples_ms']) for a,r in perf.items()}
        comparisons.append(dict(sequence=q,shape=[1,40,q,128],C=c,N=n,W=w,best_ms=best,
            minimum_latency_reduction_percent=100*(1-best[ARMS[1]]/best[ARMS[0]]),
            elapsed_cycle_reduction_percent=100*(1-b['cycles_per_W']/a['cycles_per_W']),
            cycles_per_W={arm:r['cycles_per_W'] for arm,r in pair.items()},MHz={arm:r['MHz'] for arm,r in pair.items()},
            TC_percent={arm:num(r['metrics'][TC]) for arm,r in pair.items()},TMEM_percent={arm:num(r['metrics'][TM]) for arm,r in pair.items()},
            effective_dense_FA_TFLOPS={arm:4*40*q*q*128/(ms*1e9) for arm,ms in best.items()},
            raw_reads=a['raw_reads'],raw_writes=a['raw_writes'],actual_FP8_ops=4*w*256*128*128,tensor_instructions=16*w))
    quality=[]
    for q in (127,129,257,8065,8193):
        for seed in (0,1,13):
            pair=[next(x['result'] for x in rows if x['directory']==f'{a}_{q}_seed{seed}') for a in ARMS]
            assert pair[0]['output_digest']==pair[1]['output_digest'] and pair[0]['inputs']==pair[1]['inputs']
            assert pair[0]['against_original_bf16_FP32_golden']==pair[1]['against_original_bf16_FP32_golden']
            quality.append(dict(sequence=q,seed=seed,control_treatment_bitwise_equal=True,metrics=pair[0]['against_original_bf16_FP32_golden']))
    summary=dict(status='PASS_REVIEWED_NATIVE_WAIT_EVIDENCE',provenance=gate['provenance'],counts=dict(smoke=30,identity=2,perf=4,counters=4),
       observation_review=observations,comparisons=comparisons,quality=quality,results=rows,
       caveats=['Full native FA math, quantization and O strategy retained; treatment is bitwise equal to same-input control on tested shapes.',
        'Golden is chunked FP32 attention on original BF16 inputs; original LP quality thresholds are not a strict maximum absolute error guarantee.',
        'Large shapes use same-input native control and complete audited cubin identity, not quadratic FP32 golden.',
        'Both S-full waits and all named notifications remain; only QK0 wait moves past PV1.',
        'Compiler reallocates registers, including MOV.SPILL/R2UR.FILL 2 to 4 each; no LDL/STL or local stack.',
        'Supplemental observation review preserves original labels; sampled activity is not proof of exclusivity.',
        'NSYS and NCU are separate captures; no cross-capture exact clock correction.'])
    save(H/'SUMMARY.json',summary)
    lines=['# 完整LP-FA4：QK0完成等待后移','',
      '保留完整row_max、exp、row_sum、P量化及原生动态O correction；输入为相同BF16样本的external MXFP8，broadcast B1、LD.RED硬件max、1CTA双Q。只改变MMA角色的等待放置。','',
      '## 两个H40 shape的主kernel性能','',
      '预热10次、正式2次，取NSYS主kernel设备时长最小值；初始化、量化、编译、host循环与等待均不计入。','',
      '| Shape | 原位置 ms | 后移 ms | 最小时延减少 | effective dense FA TFLOPS 前→后 |','|---|---:|---:|---:|---|']
    for r in comparisons:
        b=r['best_ms'];tf=r['effective_dense_FA_TFLOPS']
        lines.append(f"| (1,40,{r['sequence']},128) | {b[ARMS[0]]:.6f} | {b[ARMS[1]]:.6f} | {r['minimum_latency_reduction_percent']:.3f}% | {tf[ARMS[0]]:.3f} → {tf[ARMS[1]]:.3f} |")
    lines+=['','TFLOPS分子为4×40×S²×128的有效dense FA运算量，不包括padding额外MMA；TC活跃比例与整卡标称峰值利用率是不同指标。','',
      '| 批次 | 两次主kernel ms | 原eligible | 补充审查采用 |','|---|---|---|---|']
    for x in rows:
        r=x['result']
        if r['phase']=='perf':lines.append(f"| {x['directory']} | {', '.join(f'{v:.6f}' for v in r['samples_ms'])} | {r['eligible']} | {x['admitted']} |")
    lines+=['','## 周期、运行频率与真实工作量','',
      '| S | elapsed cycles/步 前→后 | 周期减少 | TC active 前→后 | 同次NCU推导MHz 前→后 |','|---:|---|---:|---|---|']
    for r in comparisons:
        cy=r['cycles_per_W'];tc=r['TC_percent'];hz=r['MHz']
        lines.append(f"| {r['sequence']} | {cy[ARMS[0]]:.3f} → {cy[ARMS[1]]:.3f} | {r['elapsed_cycle_reduction_percent']:.3f}% | {tc[ARMS[0]]:.2f}% → {tc[ARMS[1]]:.2f}% | {hz[ARMS[0]]:.3f} → {hz[ARMS[1]]:.3f} |")
    lines+=['','归一周期为平均SM elapsed cycles×148/W，W=40ceil(S/256)ceil(S/128)。同shape两臂的实际FP8 MMA ops、tensor指令数、raw TMEM读和写均完全一致；没有依靠减少MMA、score/P流量或改变O correction实际工作量获得结果。原始整数见SUMMARY.json。','',
      '两个样本不能证明微小差异的统计显著性。NCU与NSYS为独立捕获，不能把上述频率跨批次用于精确修正最优NSYS时延。','',
      '## 精度与稳定性','',
      '五个H40非对齐长度、三个seed、两臂共30个worker，各20次重复均有限、逐位稳定且与同量化输入control逐位一致。每个小shape均重新计算原BF16输入的分块FP32参考；两臂质量指标完全相同。','',
      '| S | seed | cosine | SQNR dB | 相对L2 | max_abs | RMSE |','|---:|---:|---:|---:|---:|---:|---:|']
    for r in quality:
        q=r['metrics'];lines.append(f"| {r['sequence']} | {r['seed']} | {q['cosine']:.9f} | {q['sqnr_db']:.6f} | {q['relative_l2']:.9f} | {q['max_abs']:.9f} | {q['rmse']:.9f} |")
    lines+=['','这沿用原LP-FA4质量门，不是严格max_abs容差。两个大shape重新生成输入、重新编译并对照同输入control AOT输出逐位相同；不声称大shape运行了二次复杂度FP32 golden。','',
      '## 等待位置及代码身份','',
      '完整cubin control=1fa1d5c2e94186237a40fe87f438dc0cc5d409871be87ed132bc046ec3ef4145，后移版=66d3b48cac011c2c6f017989c4bd41ddde199443a84dd673b0e138e8142d5da9。两个大shape与对应q8193完整cubin一致，NCU实际加载的完整函数机器码也核验通过。','',
      '原QK0等待0x4570在PV1之前；后移版PV1四条MMA位于0x4750..0x4870，V释放commit保留于0x4880，QK0等待移至0x4890；p0 named等待仍在0x48b0，QK1 scale copy从0x4910开始，QK1等待仍在0x4ab0。所有可能复用/冲突的后续QK1操作前仍有明确QK0完成观察。','',
      '只修改mma函数。48条MMA、4条LD.RED以及所有UTCCP/TMA/P写入/SYNCS/BAR/FENCE/exp/row_sum/FP8转换静态数量保持；REG128、STACK0、LOCAL0，无LDL/STL。MOV.SPILL/R2UR.FILL各从2增到4，另有少量整数/寄存器/排程变化；不能称为只移动一条机器指令。','',
      '## 活动监测与证据范围','',
      '运行前等待两次实际空闲观测，运行中保留pmon及GPU配置样本，未暂停外部任务或修改clock/power。no_launch_attempts中的记录均在GPU worker启动前超时，明确不作为性能数据。正式批次的原eligible与补充采用状态分开保存，严格空行表头审查不会豁免真实外部活动；采样也不构成绝对独占保证。','',
      '本轮回答等待放置在完整softmax下是否仍有收益。与此前constant-P诊断的对比需要同时看周期和时延；这不是删除某数学组件，也不能将不同消融的收益直接相加。']
    (H/'RESULTS.md').write_text('\n'.join(lines)+'\n')
    files=[];excluded=[]
    for f in sorted(H.rglob('*')):
        if not f.is_file() or '__pycache__' in f.parts or f.name=='evidence_manifest.json':continue
        row=dict(path=f.relative_to(H).as_posix(),bytes=f.stat().st_size,sha256=sha(f))
        (excluded if f.suffix=='.nsys-rep' else files).append(row)
    save(H/'evidence_manifest.json',dict(files=files,excluded_remote_retained=excluded,summary_sha256=sha(H/'SUMMARY.json'),report_sha256=sha(H/'RESULTS.md')))
    archive=P/'lp_native_wait_evidence_v1.tar.gz';assert not archive.exists()
    with tarfile.open(archive,'w:gz') as t:
        for row in files:t.add(H/row['path'],arcname=row['path'],recursive=False)
        t.add(H/'evidence_manifest.json',arcname='evidence_manifest.json')
    print(json.dumps(dict(status=summary['status'],comparisons=comparisons,archive=str(archive),bytes=archive.stat().st_size,sha256=sha(archive),files=len(files)),indent=2))
if __name__=='__main__':main()
