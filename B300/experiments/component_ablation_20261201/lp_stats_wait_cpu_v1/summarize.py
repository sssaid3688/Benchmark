"""Verify actual captured code, work and timing; archive this isolated experiment."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tarfile

H=Path(__file__).resolve().parent
P=H.parent
sys.path.insert(0,str(P))
from extract_lp_ncu_cubin import extract
from prepare_recompiled_corr_policy import parse_sections,encode
from run_combo_counters import OPS,INST,READ,WRITE

ARMS=('control','skip_interior_wait')
TC='sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'
TM='sm__mem_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def integer(s):return int(s.replace(',',''))
def number(s):return float(s.replace(',',''))
def save(p,x):p.write_text(json.dumps(x,indent=2)+'\n')

def main():
    gate=json.loads((H/'smoke_v1/gate.json').read_text())
    even=json.loads((H/'even_boundary_v1/gate.json').read_text())
    review=json.loads((H/'static_review.json').read_text())
    assert gate['status']=='PASS_STATS_WAIT_ALL_SHAPES_AND_STATIC_GATE'
    assert even['status']=='PASS_PERSISTENT_EVEN_N_BOUNDARY'
    assert review['status']=='PASS_SOURCE_AND_STATIC_WAIT_GUARD_AUDIT'
    assert gate['provenance']['driver_sha256']==sha(H/'run.py')==even['driver_sha256']
    assert len(gate['workers'])==24 and len(even['runs'])==6
    for row in gate['workers']:
        p=Path(row['path']);assert sha(p)==row['sha256']
    for row in even['runs']:
        p=Path(row['path']);assert sha(p)==row['sha256']
    suite=json.loads((H/'suite_v1.json').read_text())
    assert suite['status']=='ALL_TEN_JOBS_COMPLETE_REVIEW_ELIGIBILITY'
    assert suite['gates']=={'smoke_v1':sha(H/'smoke_v1/gate.json'),'even_boundary_v1':sha(H/'even_boundary_v1/gate.json')}
    files=sorted(H.glob('*/result.json'))+sorted((H/'smoke_v1').glob('*/result.json'))
    results=[]
    for f in files:
        r=json.loads(f.read_text());assert r['status'].startswith('PASS_STATS_WAIT_')
        assert r['provenance']==gate['provenance']
        w=f.parent/'worker';assert sha(w/'run.json')==r['worker_json_sha256']
        assert r['finite'] and r['repeat_bitwise_equal'] and r['control_bitwise_equal']
        raw,details=extract((w/'selected.o').read_bytes())
        assert raw==(w/'selected.cubin').read_bytes()
        assert hashlib.sha256(raw).hexdigest()==r['selected_cubin_sha256']
        assert sha(w/'selected.o')==r['selected_object_sha256']
        body=parse_sections((w/'selected.sass').read_text())[r['function']];words=encode(body)
        assert hashlib.sha256(words).hexdigest()==r['function_sha256'] and raw.count(words)==1
        if r['phase']!='smoke':
            assert r['compiled_cubin_sha256']==gate['compiled_cubin_sha256'][r['arm']]['8193']
        if 'ncu_report' in r:
            nr=Path(r['ncu_report']);assert sha(nr)==r['report_sha256'] and nr.read_bytes().count(words)==1
            assert r['actual_full_function_bytes_match'] and r['selected_source_matches']
        if 'sqlite_sha256' in r:
            db=f.parent/'profile/capture.sqlite';assert sha(db)==r['sqlite_sha256']
            with sqlite3.connect(f'file:{db.as_posix()}?mode=ro',uri=True) as con:
                vals=list(con.execute('select start,end,gridX,blockX,dynamicSharedMemory from CUPTI_ACTIVITY_KIND_KERNEL order by start'))
            assert len(vals)==2 and [(x[1]-x[0])/1e6 for x in vals]==r['samples_ms']
            assert all(x[2:]==(148,512,190464) for x in vals)
        if r['eligible']:assert r['observation']['configured_clock_power']==['2032, 3996, 1100.00']
        results.append(dict(directory=f.parent.name,path=str(f),sha256=sha(f),result=r))
    for row in even['runs']:
        f=Path(row['path']);r=json.loads(f.read_text());w=f.parent
        assert r['repeat_stress_calls']==20 and r['finite'] and r['repeat_bitwise_equal'] and r['control_bitwise_equal']
        raw,_=extract((w/'selected.o').read_bytes())
        assert raw==(w/'selected.cubin').read_bytes()
        assert hashlib.sha256(raw).hexdigest()==gate['compiled_cubin_sha256'][r['arm']]['8193']
    comparisons=[]
    for s in (170100,510300):
        c=40*((s+255)//256);n=(s+127)//128;w=c*n
        selected={}
        for arm in ARMS:
            candidates=[x for x in results if x['result']['phase']=='counters' and x['result']['arm']==arm and x['result']['shape'][2]==s and x['result']['eligible']]
            assert len(candidates)>=1
            selected[arm]=candidates[-1]
        pair={a:x['result'] for a,x in selected.items()}
        for r in pair.values():
            assert integer(r['metrics'][OPS])==4*w*256*128*128 and integer(r['metrics'][INST])==16*w
            assert r['raw_reads']==1024*c and r['raw_writes']==128*w
        perf={arm:[x for x in results if x['result']['phase']=='perf' and x['result']['arm']==arm and x['result']['shape'][2]==s and x['result']['eligible']] for arm in ARMS}
        best={arm:min(min(x['result']['samples_ms']) for x in rows) for arm,rows in perf.items()}
        comparisons.append(dict(sequence=s,shape=[1,40,s,128],C=c,N=n,W=w,
            selected_counters={a:x['directory'] for a,x in selected.items()},
            best_all_eligible_ms=best,minimum_latency_reduction_percent=100*(1-best[ARMS[1]]/best[ARMS[0]]),
            elapsed_cycle_reduction_percent=100*(1-number(pair[ARMS[1]]['metrics']['sm__cycles_elapsed.avg'])/number(pair[ARMS[0]]['metrics']['sm__cycles_elapsed.avg'])),
            cycles_per_W={a:r['cycles_per_W'] for a,r in pair.items()},
            TC_percent={a:number(r['metrics'][TC]) for a,r in pair.items()},TMEM_percent={a:number(r['metrics'][TM]) for a,r in pair.items()},
            MHz={a:r['MHz'] for a,r in pair.items()},
            tmem_raw_reads=1024*c,tmem_raw_writes=128*w,actual_FP8_ops=4*w*256*128*128,tensor_instructions=16*w,
            interior_acquires_removed_per_softmax_role=c*max(n-2,0)))
    summary=dict(status='PASS_REVIEWED_STATS_WAIT_EVIDENCE',provenance=gate['provenance'],
        smoke_gate_sha256=sha(H/'smoke_v1/gate.json'),even_gate_sha256=sha(H/'even_boundary_v1/gate.json'),static_review_sha256=sha(H/'static_review.json'),
        counts=dict(main_smoke_workers=24,even_N_workers=6,formal_batches=len(results)-24),results=results,comparisons=comparisons,
        caveats=['Both arms use constant P, local scale=1 and fixed O skip; neither is mathematically correct FA.',
        'Only the interior stats-empty acquire is bypassed. First/last waits, all releases, phase changes, score-ready and P/O handshakes remain.',
        'Compiler register allocation and scheduling also change. This tests a dependency, not a single wait instruction latency.',
        'NSYS main-kernel time and NCU cycles are different captures. Runtime clocks are not fixed.',
        'Eligible means no foreign GPU work observed in sampled process envelope and configured clock/power stable; it is not proof of exclusive GPU ownership.',
        'Two timing samples per batch do not establish significance for small differences. Keep all samples.'])
    save(H/'SUMMARY.json',summary)
    lines=['# LP-FA4：只跳过内部 stats-empty 等待','',
        '本轮两个shape均为B=1、H=40、D=128。两臂从constant-P + local scale=1 + O全跳过的同一母本出发，仅将内部稳态stats-empty acquire改为最后一次才等待。首步、末步、所有release、phase翻转、Sready、P/O及persistent首尾交接仍保留。该实验改变了FA数学，仅用于瓶颈定位。','',
        '## 主kernel实测','', '每批预热10次、正式2次；只取NSYS记录的主kernel设备时长。下表为本轮各臂全部合格样本最小值。','',
        '| Shape | 保留内部等待 ms | 跳过内部等待 ms | 最小时延减少 |','|---|---:|---:|---:|']
    for r in comparisons:
        b=r['best_all_eligible_ms'];lines.append(f"| (1,40,{r['sequence']},128) | {b[ARMS[0]]:.6f} | {b[ARMS[1]]:.6f} | {r['minimum_latency_reduction_percent']:.3f}% |")
    lines+=['','所有正式时延样本：','','| 批次 | 两次主kernel ms | eligible |','|---|---|---|']
    for row in results:
        r=row['result']
        if r['phase']=='perf':lines.append(f"| {row['directory']} | {', '.join(f'{v:.6f}' for v in r['samples_ms'])} | {r['eligible']} |")
    lines+=['','## 周期、活跃率与工作量','', '| S | elapsed周期减少 | TC active 前→后 | elapsed cycles/逻辑步 前→后 | 同次NCU推导MHz 前→后 |','|---:|---:|---|---|---|']
    for r in comparisons:
        tc=r['TC_percent'];cy=r['cycles_per_W'];hz=r['MHz']
        lines.append(f"| {r['sequence']} | {r['elapsed_cycle_reduction_percent']:.3f}% | {tc[ARMS[0]]:.2f}% → {tc[ARMS[1]]:.2f}% | {cy[ARMS[0]]:.3f} → {cy[ARMS[1]]:.3f} | {hz[ARMS[0]]:.3f} → {hz[ARMS[1]]:.3f} |")
    lines+=['','周期归一仍为平均SM elapsed cycles×148/W，其中C=40×ceil(S/256)、N=ceil(S/128)、W=C×N。TC/TMEM百分比可能重叠，不能相加成互斥时间；推导MHz仅属于同次NCU捕获，不能精确套到另一批NSYS最小值。','',
        '四组普通counter均须通过原监测标签筛选。两臂实际FP8 MMA ops、tensor指令数、TMEM raw读写分别完全相同：','',
        '| S | FP8 MMA ops | Tensor指令 | raw TMEM读 | raw TMEM写 | 每个softmax角色省去的内部acquire次数（源语义） |','|---:|---:|---:|---:|---:|---:|']
    for r in comparisons:lines.append(f"| {r['sequence']} | {r['actual_FP8_ops']} | {r['tensor_instructions']} | {r['tmem_raw_reads']} | {r['tmem_raw_writes']} | {r['interior_acquires_removed_per_softmax_role']} |")
    lines+=['','源语义计数为C×(N−2)，不等于实际轮询指令数。读取保持1024C，写入保持128CN；raw单位不能直接当作字节。没有靠减少MMA或P写入量获得收益。','',
        '## 输出与实际机器码验证','',
        'H40的S=127/129/257/8193，seed=0/1/13，两臂各20次重复，共24个worker；另补S=8065（N=64、1280个double-Q tile）相同三种seed和20次重复，共6个worker。全部输出有限、重复逐位一致、与同输入控制版本逐位一致。8065与8193覆盖persistent路径下偶数/奇数N相位，并使用相同完整cubin。两个大shape也在各自当前量化输入上直接调用控制AOT，逐位对照通过。这是诊断版本间的一致性，不是相对正确FA golden的准确率声明。','',
        '每个大shape新编译的完整cubin与对应q8193审计文件完全相同；实际NCU报告中的完整函数机器码也验证一致。static_review.json确认只改变softmax_step函数，48条MMA、24条UTCCP、12条TMA load、4条TMA store、8条P STTM.x8及所有同步指令静态数量相同；等待仍存在于机器码，通过条件分支动态跳过。REG128、STACK0，无LDL/STL。','',
        'SASS的a8f0分支只在最后一个steady迭代进入a920 stats-empty wait；每轮a570的Sready等待、a950/a970的phase翻转和abd0尾部等待保留。两处O guard仍是VOTEU.ANY !PT与0!=0条件，O body持续跳过。编译器同时调整寄存器和排程，净增8条静态指令。','',
        'identity_control捕获观察到外部GPU任务时，仅用于实际加载代码身份验证，不使用该次时延。所有原监控标签保留；性能/普通counter表只接受合格批次。','',
        '## 解释边界','',
        '本轮结果与保留所有同步的local-scale母本比较：跳过内部等待后，两个shape的elapsed周期反而分别增加约0.83%与0.71%，TC active也略降，未释放明显的周期预算。长shape本次NSYS最小值略好，而同次NCU捕获表现为频率提高、周期略增；不能将小幅时间收益解释为等待消除的净收益，更不能跨捕获做精确频率归因。','',
        '大量内部等待被跳过而周期没有改善，支持这条等待在该constant-P诊断流水中大多已被其他进度约束覆盖。分支开销与编译排程变化也影响微小差值，所以不宣称其原始成本严格为零。不能凭源代码有等待就把全部非TC时间算给它，也不能据此在正确FA中直接删除动态scale的同步。','',
        '下一步应检查剩余P/S TMEM别名带来的score-ready/score-drain依赖，以及MMA、UTCCP scale搬运、TMA/SMEM路径的实际重叠。不能直接删除这些保护；需要独立存储或明确依赖证明、相同动态MMA工作量和新一轮测量。','',
        'SUMMARY.json保留所有结果、样本、哈希及推导量；static_review.json记录具体机器码分支；suite_v1.json记录顺序执行及两个前置验证门。原始NSYS报告留在远端，SQLite与其SHA随归档保存。']
    (H/'RESULTS.md').write_text('\n'.join(lines)+'\n')
    entries=[];excluded=[]
    for f in sorted(H.rglob('*')):
        if not f.is_file() or '__pycache__' in f.parts or f.name=='evidence_manifest.json':continue
        row=dict(path=f.relative_to(H).as_posix(),bytes=f.stat().st_size,sha256=sha(f))
        (excluded if f.suffix=='.nsys-rep' else entries).append(row)
    save(H/'evidence_manifest.json',dict(files=entries,excluded_remote_retained=excluded,summary_sha256=sha(H/'SUMMARY.json'),report_sha256=sha(H/'RESULTS.md')))
    archive=P/'lp_stats_wait_evidence_v1.tar.gz';assert not archive.exists()
    with tarfile.open(archive,'w:gz') as t:
        for row in entries:t.add(H/row['path'],arcname=row['path'],recursive=False)
        t.add(H/'evidence_manifest.json',arcname='evidence_manifest.json')
    print(json.dumps(dict(status=summary['status'],comparisons=comparisons,archive=str(archive),archive_sha256=sha(archive),bytes=archive.stat().st_size,files=len(entries)),indent=2))

if __name__=='__main__':main()
