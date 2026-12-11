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
ARMS=('control','skip_steady_drain')
TC='sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'
TM='sm__mem_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def num(x):return float(x.replace(',',''))
def integer(x):return int(x.replace(',',''))
def save(p,x):p.write_text(json.dumps(x,indent=2)+'\n')

def main():
    gate=json.loads((H/'smoke_v1/gate.json').read_text())
    assert gate['status']=='PASS_SCORE_DRAIN_ALL_SHAPES_AND_STATIC_GATE' and len(gate['workers'])==30
    assert gate['provenance']['driver_sha256']==sha(H/'run.py')=='71332f8868472f1697563a992ca3e8b8f5181d5728d36b1770e91661cc6eea6b'
    assert json.loads((H/'static_review.json').read_text())['status']=='PASS_SCORE_DRAIN_STATIC_AUDIT'
    assert json.loads((H/'suite_v1.json').read_text())['status']=='ALL_TEN_JOBS_COMPLETE_REVIEW_ELIGIBILITY'
    observations=json.loads((H/'observation_review.json').read_text())
    obs={r['directory']:r for r in observations['rows']}
    rows=[]
    for f in sorted((H/'smoke_v1').glob('*/result.json'))+sorted(H.glob('*/result.json')):
        r=json.loads(f.read_text());assert r['status'].startswith('PASS_SCORE_DRAIN_') and r['provenance']==gate['provenance']
        w=f.parent/'worker';assert sha(w/'run.json')==r['worker_json_sha256']
        assert r['finite'] and r['repeat_bitwise_equal'] and r['control_bitwise_equal']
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
    for s in (170100,510300):
        c=40*((s+255)//256);n=(s+127)//128;w=c*n
        pair={arm:next(x['result'] for x in rows if x['directory']==f'counters_{arm}_{s}_v1' and x['admitted']) for arm in ARMS}
        for r in pair.values():
            assert integer(r['metrics'][OPS])==4*w*256*128*128 and integer(r['metrics'][INST])==16*w
            assert r['raw_reads']==1024*c and r['raw_writes']==128*w
            assert r['observation']['configured_clock_power']==['2032, 3996, 1100.00']
        best={a:min(min(x['result']['samples_ms']) for x in rows if x['result']['phase']=='perf' and x['result']['arm']==a and x['result']['shape'][2]==s and x['admitted']) for a in ARMS}
        a,b=[pair[x] for x in ARMS]
        comparisons.append(dict(sequence=s,shape=[1,40,s,128],C=c,N=n,W=w,best_ms=best,
            minimum_latency_reduction_percent=100*(1-best[ARMS[1]]/best[ARMS[0]]),
            elapsed_cycle_reduction_percent=100*(1-b['cycles_per_W']/a['cycles_per_W']),
            cycles_per_W={arm:r['cycles_per_W'] for arm,r in pair.items()},MHz={arm:r['MHz'] for arm,r in pair.items()},
            TC_percent={arm:num(r['metrics'][TC]) for arm,r in pair.items()},TMEM_percent={arm:num(r['metrics'][TM]) for arm,r in pair.items()},
            raw_reads=1024*c,raw_writes=128*w,actual_FP8_ops=4*w*256*128*128,tensor_instructions=16*w,
            p0_notification_pairs_removed=c*(n-1),p1_notification_pairs_removed=c*(n-2)))
    summary=dict(status='PASS_REVIEWED_SCORE_DRAIN_EVIDENCE',provenance=gate['provenance'],counts=dict(smoke=30,identity=2,perf=4,counters=4),
        observation_review=observations,comparisons=comparisons,results=rows,
        caveats=['Both arms are constant-P/local-scale/Oskip mathematical diagnostics, not correct FA.',
        'Only score-drain producer/consumer pairs are removed. Original stats-empty waits are retained.',
        'Compiler register allocation and scheduling change, although all non-target source calls and protected opcode counts remain.',
        'Some raw formal batches have UNKNOWN due to an exact headerless empty pmon row; supplemental schema review admits them without rewriting original labels.',
        'All sampled activity observations can miss work between samples; no exclusivity claim.',
        'NSYS and NCU are separate captures; frequency and latency percentages must not be mixed across captures.'])
    # Count rather than assume how many original UNKNOWNs were reviewed.
    summary['raw_formal_unknown_review_count']=sum(x['status']=='PASS_EXACT_EMPTY_ROW_SCHEMA_REVIEW' for x in observations['rows'])
    save(H/'SUMMARY.json',summary)
    lines=['# LP-FA4：score-drain通知消融','',
      '两个目标shape均为(1,40,S,128)。母本是constant-P + 本地scale=1 + O全跳过，原stats-empty等待完整保留；处理版只配对省去无score reader的稳态named通知。两臂都是数学诊断，不是正确FA。','',
      '## 主kernel时延','', '10次预热、2次正式调用，取NSYS设备主kernel时长最小值；设置、host循环、等待及启动间隙不计入。','',
      '| Shape | 保留通知 ms | 跳过通知 ms | 最小时延减少 |','|---|---:|---:|---:|']
    for r in comparisons:
        b=r['best_ms'];lines.append(f"| (1,40,{r['sequence']},128) | {b[ARMS[0]]:.6f} | {b[ARMS[1]]:.6f} | {r['minimum_latency_reduction_percent']:.3f}% |")
    lines+=['','全部样本和原监测状态：','','| 批次 | 两次 ms | 原eligible | 补充审查后采用 |','|---|---|---|---|']
    for x in rows:
        r=x['result']
        if r['phase']=='perf':lines.append(f"| {x['directory']} | {', '.join(f'{v:.6f}' for v in r['samples_ms'])} | {r['eligible']} | {x['admitted']} |")
    lines+=['','## 周期与真实工作量','', '| S | 周期减少 | elapsed cycles/逻辑步 前→后 | TC active 前→后 | 同次NCU推导MHz 前→后 |','|---:|---:|---|---|---|']
    for r in comparisons:
        cy=r['cycles_per_W'];tc=r['TC_percent'];hz=r['MHz']
        lines.append(f"| {r['sequence']} | {r['elapsed_cycle_reduction_percent']:.3f}% | {cy[ARMS[0]]:.3f} → {cy[ARMS[1]]:.3f} | {tc[ARMS[0]]:.2f}% → {tc[ARMS[1]]:.2f}% | {hz[ARMS[0]]:.3f} → {hz[ARMS[1]]:.3f} |")
    lines+=['','归一化为平均SM elapsed cycles×148/W，C=40ceil(S/256)、N=ceil(S/128)、W=C×N。两shape周期只下降约1%，没有释放大块非TC预算；长shape最小时延改善更明显，但伴随同次NCU运行频率上升。不能把跨捕获时延差全部归因于去通知，也不能把两次样本的小差值视为统计显著性。','',
      '两shape实际MMA ops及tensor指令数与control分别完全相同；raw TMEM读保持27238400/81674240（1024C），写保持4524979200/40704399360（128CN）。未靠减少MMA或P写入得到收益。源语义每tile省去N−1对p0通知、N−2对p1通知；它不是实际轮询或stall次数。','',
      '## 只删除了什么','',
      'p0的arrive/wait对应同轮S0(j)→QK1(j)，仅稳态j≥1省去；p1对应S1(j)→QK0(j+1)，省去内部j=1..N−2。p1末尾通知仍由下一persistent tile消费。首KV真实score reader、首persistent例外、所有fence、MMA自身S-full、softmax Sready、stats、P/O、TMA/SMEM及首尾O交接均保留。融合的跨persistent bridge也未改动。','',
      '只修改mma与softmax_step两个函数，排除目标named barrier与编译期条件调用后，其余调用AST多重集完全一致。实际SASS中BAR.SYNC.DEFER_BLOCKING 16→15、BAR.ARV 9→8；保留的稳态p1消费者仅首轮执行，p1生产者仅末轮执行。原始首KV两处arrive和跨tile两处wait仍在。','',
      '48条MMA、24条UTCCP、12条TMA load、4条TMA store、8条P STTM.x8、所有SYNCS与FENCE以及浮点算术指令数量相同；REG128、STACK0、LOCAL0，无LDL/STL。MMA有4条寄存器分配变化、两条P store指针寄存器变化、UTCCP调度字段变化，不能声称仅改了barrier机器字。动态工作量已另行核对。','',
      'host-only CuTe布局编译算出各SFA/SFB占4列，一组共8列。实际UTCCP基址为64/68、96/100、192/196、224/228，首tile临时基址256/260、384/388，与P0 32..63和P1 160..191不相交。原QK完成保护保留，所以没有以地址冲突换取性能。','',
      '## 输出和监测证据','',
      '127/129/257/8065/8193五个H40长度×3个seed×2臂，共30个worker，每个20次重复。输出有限、重复逐位一致、与同量化输入control逐位一致。8065/8193分别覆盖N=64/65及persistent多tile，完整cubin相同；q127自动q_stage=1，处理版与control cubin相同。两个大shape也重新编译并验证完整cubin与q8193审计文件一致，再用同输入control AOT逐位检查。实际NCU报告中的完整函数机器码核验通过。','',
      '部分原eligible=false的唯一原因是pmon省略了空行表头。独立review要求其原始数据行严格为GPU 0加11个“-”，与同一次run中有表头、已解析的空行完全一致，返回码0、无stderr、无pmon PID、同次compute-app快照无foreign PID；再对整段原进程窗口和1秒padding复算。所有原telemetry/result保持不变，采用状态另列于observation_review.json。没有真实外部活动的批次被改成通过，也没有缩短这类schema审查的时间窗口。采样仍不构成绝对独占证明。','',
      '结论：score-drain通知在该constant-P流水中只暴露约1%的周期成本；结合此前内部stats-empty的无收益结果，剩余约三分之一非TC时间不能主要归给这两条通知。后续需要检查MMA自身完成等待的放置、scale/P地址生命周期和供给重叠；本轮没有删除那些等待，也不声称已经唯一定位最终瓶颈。']
    (H/'RESULTS.md').write_text('\n'.join(lines)+'\n')
    files=[];excluded=[]
    for f in sorted(H.rglob('*')):
        if not f.is_file() or '__pycache__' in f.parts or f.name=='evidence_manifest.json':continue
        row=dict(path=f.relative_to(H).as_posix(),bytes=f.stat().st_size,sha256=sha(f))
        (excluded if f.suffix=='.nsys-rep' else files).append(row)
    save(H/'evidence_manifest.json',dict(files=files,excluded_remote_retained=excluded,summary_sha256=sha(H/'SUMMARY.json'),report_sha256=sha(H/'RESULTS.md')))
    archive=P/'lp_score_drain_evidence_v1.tar.gz';assert not archive.exists()
    with tarfile.open(archive,'w:gz') as t:
        for row in files:t.add(H/row['path'],arcname=row['path'],recursive=False)
        t.add(H/'evidence_manifest.json',arcname='evidence_manifest.json')
    print(json.dumps(dict(status=summary['status'],comparisons=comparisons,archive=str(archive),bytes=archive.stat().st_size,sha256=sha(archive),files=len(files)),indent=2))

if __name__=='__main__':main()
