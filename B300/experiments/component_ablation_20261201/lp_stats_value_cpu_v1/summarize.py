"""Read-only verification of collected evidence, followed by a new local report/archive."""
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

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def integer(x):return int(x.replace(',',''))
def save(p,x):Path(p).write_text(json.dumps(x,indent=2)+'\n')

def main():
    gate=json.loads((H/'smoke_v3/gate.json').read_text());assert gate['status']=='PASS_STATS_VALUE_ALL_SHAPES_AND_STATIC_GATE'
    assert gate['provenance']['driver_sha256']==sha(H/'run.py')
    results=[]
    for f in sorted(H.glob('*/result.json'))+sorted((H/'smoke_v3').glob('*/result.json')):
        r=json.loads(f.read_text());assert r['status'].startswith('PASS_STATS_VALUE_')
        assert r['provenance']==gate['provenance']
        assert r['finite'] and r['repeat_bitwise_equal'] and r['control_bitwise_equal']
        w=f.parent/'worker';assert sha(w/'run.json')==r['worker_json_sha256']
        raw,details=extract((w/'selected.o').read_bytes());assert raw==(w/'selected.cubin').read_bytes()
        assert hashlib.sha256(raw).hexdigest()==r['selected_cubin_sha256']
        funcs=parse_sections((w/'selected.sass').read_text());body=funcs[r['function']];words=encode(body)
        assert hashlib.sha256(words).hexdigest()==r['function_sha256'] and raw.count(words)==1
        if 'ncu_report' in r:
            nr=Path(r['ncu_report']);assert sha(nr)==r['report_sha256'] and nr.read_bytes().count(words)==1
            assert r['actual_full_function_bytes_match'] and r['selected_source_matches']
        if 'sqlite_sha256' in r:
            db=f.parent/'profile/capture.sqlite';assert sha(db)==r['sqlite_sha256']
            with sqlite3.connect(f'file:{db.as_posix()}?mode=ro',uri=True) as con:
                vals=list(con.execute('select start,end from CUPTI_ACTIVITY_KIND_KERNEL order by start'))
            assert [(b-a)/1e6 for a,b in vals]==r['samples_ms'] and len(vals)==2
        if r['eligible']:assert r['observation']['configured_clock_power']==['2032, 3996, 1100.00']
        results.append(dict(directory=f.parent.name,path=str(f),sha256=sha(f),result=r))
    assert len(results)==20
    comparisons=[]
    for s in (170100,510300):
        c=40*((s+255)//256);n=(s+127)//128;w=c*n
        pair={a:json.loads((H/f'counters_{a}_{s}_v1/result.json').read_text()) for a in ('control','local_scale')}
        for r in pair.values():
            assert r['eligible'] and integer(r['metrics'][OPS])==4*w*256*128*128 and integer(r['metrics'][INST])==16*w
        a,b=pair['control'],pair['local_scale'];delta=8*c*(n-1)
        assert a['raw_reads']-b['raw_reads']==delta==a['raw_writes']-b['raw_writes']
        assert b['raw_reads']==1024*c and b['raw_writes']==128*w
        perf={arm:[r['result'] for r in results if r['result']['phase']=='perf' and r['result']['arm']==arm and r['result']['shape'][2]==s and r['result']['eligible']] for arm in pair}
        best={arm:min(min(r['samples_ms']) for r in rs) for arm,rs in perf.items()}
        cy_a=float(a['metrics']['sm__cycles_elapsed.avg']);cy_b=float(b['metrics']['sm__cycles_elapsed.avg'])
        comparisons.append(dict(sequence=s,best_all_eligible_ms=best,all_eligible_best_latency_reduction_percent=100*(1-best['local_scale']/best['control']),
            elapsed_cycle_reduction_percent=100*(1-cy_b/cy_a),raw_scalar_difference_per_read_and_write=delta,
            normalized_cycles={arm:r['cycles_per_W'] for arm,r in pair.items()},MHz={arm:r['MHz'] for arm,r in pair.items()},
            TC_active={arm:float(r['metrics']['sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed']) for arm,r in pair.items()},
            TMEM_active_cycles={arm:r['cycles_per_W']*float(r['metrics']['sm__mem_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'])/100 for arm,r in pair.items()}))
    summary=dict(status='PASS_REVIEWED_STATS_VALUE_EVIDENCE',provenance=gate['provenance'],counts={'smoke':8,'identity':2,'perf':6,'counters':4},results=results,comparisons=comparisons,
        caveats=['All arms are constant-P mathematical diagnostics, not correct FA.','Identity control observed foreign tasks: its loaded-code identity is valid but timing is not used.','Long control v1 observed foreign tasks and is excluded. Both long v2 arms are eligible.','The all-eligible minimum may combine separate batches; paired v2 long minima are retained explicitly.','Source recompilation also changes ballot form, register allocation and scheduling. All named/sync source calls and key static counts remain; do not call the result a single scalar-load latency.'])
    save(H/'SUMMARY.json',summary)
    lines=['# LP-FA4：去除稳态 scale 值通信','',
      '两臂均以 constant-P + O-skip 为基础，属于改变 FA 数学的诊断。处理版删除 steady scalar TMEM store/load 和专用 fence，correction 本地取 1；不删除 stats-full/empty、P+O、Sready 或首尾握手。',
      '', '127/129/257/8193 四个 H40 shape 均与控制版本逐位一致，两个目标大 shape 也在同进程、同量化输入上调用控制 AOT 对照并逐位一致。小 shape 有16/32/40条静态MMA的自动特化，长shape审计版本为48条；没有把小shape错误套成大shape代码。',
      '', '## 主 kernel 性能','', '每个批次10次预热、2次正式测量；只用NSYS设备主kernel时长。下表给本次全部合格样本最小值，不宣称稳定净收益。', '',
      '| Shape | 保留通信 ms | 本地 scale=1 ms | 最小时延减少 |','|---|---:|---:|---:|']
    for r in comparisons:
        b=r['best_all_eligible_ms'];lines.append(f"| (1,40,{r['sequence']},128) | {b['control']:.6f} | {b['local_scale']:.6f} | {r['all_eligible_best_latency_reduction_percent']:.3f}% |")
    lines+=['','全部正式样本：','','| S | 版本 | 批次 | 两次 ms | 原始 eligible |','|---:|---|---|---|---|']
    for row in results:
        r=row['result']
        if r['phase']=='perf':lines.append(f"| {r['shape'][2]} | {r['arm']} | {row['directory']} | {', '.join(f'{x:.6f}' for x in r['samples_ms'])} | {r['eligible']} |")
    lines+=['','长shape control_v1确实观察到其他GPU任务，保留原记录并排除。重测的control_v2/local_scale_v2均合格；这组配对最小值为2149.697300/2179.185353 ms。表首的local_scale最小2168.635024 ms来自另外一批合格样本，不能把跨批次差值当作严格因果。短shape两样本内波动也大于其约0.67%的最小值差。没有看到稳定的大幅时延收益。',
      '', '## 普通计数器与实际删除量','', '| S | 周期减少 | TC active 前→后 | cycles/逻辑步 前→后 | 推导MHz 前→后 |','|---:|---:|---|---|---|']
    for r in comparisons:
        tc=r['TC_active'];cy=r['normalized_cycles'];hz=r['MHz']
        lines.append(f"| {r['sequence']} | {r['elapsed_cycle_reduction_percent']:.3f}% | {tc['control']:.2f}% → {tc['local_scale']:.2f}% | {cy['control']:.3f} → {cy['local_scale']:.3f} | {hz['control']:.3f} → {hz['local_scale']:.3f} |")
    lines+=['','四组counter均未观察到其他GPU进程，配置均为2032/3996 MHz、1100 W。运行频率仍会变化；NCU与NSYS是不同捕获，不能把一次频率精确套到另一批最优时延。',
      '', '两个shape的FP8 MMA ops及tensor指令数分别完全相同。删掉的标量读取和写入raw差分均精确等于 `8*C*(N−1)`：短282598400、长2543386880。处理版剩余raw LDT为27238400/81674240，即 `1024*C`；raw STT为4524979200/40704399360，即 `128*C*N`。这证明该标量通路确实消失，同时保留原P写入量；raw单位不能无条件换算成物理字节。',
      '', '实际48条MMA、24条UTCCP、12条TMA load、4条TMA store、18条UTCBAR、8条P STTM.x8以及全部named/sync指令数量相同；REG128、STACK0，无LDL/STL。原2条scalar LDTM与1条STTM消失。编译器把ballot改为 `VOTEU.ANY !PT`，对应条件恒假，因此两处O body仍跳过；O body机器码本身仍在。详见static_review.json。',
      '', '结论：在已大幅简化softmax的constant-P母本上，scale值通信仅释放约0.8%的周期，TC active仍约67%；它不能解释余下约三分之一的非TC活跃时间。下一步应单独测试内部stats-empty等待。此结论不等于全部同步都是瓶颈，也不等于原始正确FA能直接用本地1替换动态scale。',
      '', '## 证据与下一步','', 'SUMMARY.json含全部20批结果路径、SHA、原监测标签与派生量。static_review.json记录O条件和保留的同步数量。失败的smoke_v1/v2及对应旧driver保留，未当作通过门；正式门为smoke_v3/gate.json。identity_control虽观察到外部任务，但仅用于完整机器码身份验证，不使用其时延。',
      '', 'NEXT_INTERIOR_WAIT_DESIGN.md提出只省去内部稳态empty等待，保留first/last、所有release及phase翻转；30组抽象DAG检查通过，但尚未实施或运行，不能当成CUDA同步合法性证明。']
    (H/'RESULTS.md').write_text('\n'.join(lines)+'\n')
    files=[];excluded=[]
    for f in sorted(H.rglob('*')):
        if not f.is_file() or '__pycache__' in f.parts or f.name=='evidence_manifest.json':continue
        item=dict(path=f.relative_to(H).as_posix(),bytes=f.stat().st_size,sha256=sha(f))
        (excluded if f.suffix=='.nsys-rep' else files).append(item)
    manifest=dict(files=files,excluded_remote_retained=excluded,summary_sha256=sha(H/'SUMMARY.json'),report_sha256=sha(H/'RESULTS.md'))
    save(H/'evidence_manifest.json',manifest)
    archive=P/'lp_stats_value_evidence_v1.tar.gz';assert not archive.exists()
    with tarfile.open(archive,'w:gz') as t:
        for row in files:t.add(H/row['path'],arcname=row['path'],recursive=False)
        t.add(H/'evidence_manifest.json',arcname='evidence_manifest.json')
    print(json.dumps(dict(status=summary['status'],archive=str(archive),archive_sha256=sha(archive),bytes=archive.stat().st_size,files=len(files),excluded=len(excluded),comparisons=comparisons),indent=2))

if __name__=='__main__':main()
