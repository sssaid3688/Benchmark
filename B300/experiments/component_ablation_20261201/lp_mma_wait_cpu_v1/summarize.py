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
    assert gate['status']=='PASS_MMA_WAIT_ALL_SHAPES_AND_STATIC_GATE' and len(gate['workers'])==30
    assert gate['provenance']['driver_sha256']==sha(H/'run.py')=='7dfc2ff30d8cfa03cd69be763a249f28fd2dcd459b61a6446157bfd3d9a4d4f7'
    assert json.loads((H/'static_review.json').read_text())['status']=='PASS_MMA_WAIT_STATIC_AUDIT'
    assert json.loads((H/'suite_v1.json').read_text())['status']=='ALL_TEN_JOBS_COMPLETE_REVIEW_ELIGIBILITY'
    observations=json.loads((H/'observation_review.json').read_text())
    obs={r['directory']:r for r in observations['rows']}
    rows=[]
    for f in sorted((H/'smoke_v1').glob('*/result.json'))+sorted(H.glob('*/result.json')):
        r=json.loads(f.read_text());assert r['status'].startswith('PASS_MMA_WAIT_') and r['provenance']==gate['provenance']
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
    for q in (170100,510300):
        c=40*((q+255)//256);n=(q+127)//128;w=c*n
        pair={a:next(x['result'] for x in rows if x['directory']==f'counters_{a}_{q}_v1' and x['admitted']) for a in ARMS}
        perf={a:next(x['result'] for x in rows if x['directory']==f'perf_{a}_{q}_v1' and x['admitted']) for a in ARMS}
        for r in pair.values():
            assert integer(r['metrics'][OPS])==4*w*256*128*128 and integer(r['metrics'][INST])==16*w
            assert r['raw_reads']==1024*c and r['raw_writes']==128*w
            assert r['observation']['configured_clock_power']==['2032, 3996, 1100.00']
        best={a:min(r['samples_ms']) for a,r in perf.items()}
        a,b=[pair[x] for x in ARMS]
        comparisons.append(dict(sequence=q,shape=[1,40,q,128],C=c,N=n,W=w,best_ms=best,
            minimum_latency_reduction_percent=100*(1-best[ARMS[1]]/best[ARMS[0]]),
            elapsed_cycle_reduction_percent=100*(1-b['cycles_per_W']/a['cycles_per_W']),
            cycles_per_W={arm:r['cycles_per_W'] for arm,r in pair.items()},MHz={arm:r['MHz'] for arm,r in pair.items()},
            TC_percent={arm:num(r['metrics'][TC]) for arm,r in pair.items()},TMEM_percent={arm:num(r['metrics'][TM]) for arm,r in pair.items()},
            raw_reads=1024*c,raw_writes=128*w,actual_FP8_ops=4*w*256*128*128,tensor_instructions=16*w))
    summary=dict(status='PASS_REVIEWED_MMA_WAIT_EVIDENCE',provenance=gate['provenance'],counts=dict(smoke=30,identity=2,perf=4,counters=4),
       observation_review=observations,comparisons=comparisons,results=rows,
       caveats=['Both arms are constant-P/local-scale/Oskip mathematical diagnostics, not correct FA.',
        'Both S-full waits and all named notifications remain; only QK0 wait moves past PV1.',
        'Compiler reallocates registers, including MOV.SPILL/R2UR.FILL 2 to 4 each; no LDL/STL or local stack.',
        'Supplemental observation review does not rewrite original labels or prove exclusivity.',
        'NSYS and NCU are separate captures; no cross-capture exact clock correction.'])
    save(H/'SUMMARY.json',summary)
    lines=['# LP-FA4：QK0完成等待后移实验','',
      '两个目标shape为(1,40,S,128)。两臂均为constant-P + local scale=1 + O全跳过的数学诊断，不是正确FA。完整score-drain、stats及其他同步均保留。','',
      '源代码只改变MMA角色：将稳态QK0自身的S-full等待从PV1之前移到PV1提交之后、QK1准备之前。每轮两个S-full等待及全部commit、phase、TMA释放数量不变。','',
      '## 主kernel性能与周期','',
      '预热10次、正式2次，只取NSYS主kernel设备时长最小值；初始化、量化、编译、host循环和等待均不计入。','',
      '| Shape | 原位置 ms | 后移 ms | 最小时延减少 | elapsed周期减少 | TC active 前→后 |',
      '|---|---:|---:|---:|---:|---|']
    for r in comparisons:
        b=r['best_ms'];tc=r['TC_percent']
        lines.append(f"| (1,40,{r['sequence']},128) | {b[ARMS[0]]:.6f} | {b[ARMS[1]]:.6f} | {r['minimum_latency_reduction_percent']:.3f}% | {r['elapsed_cycle_reduction_percent']:.3f}% | {tc[ARMS[0]]:.2f}% → {tc[ARMS[1]]:.2f}% |")
    lines+=['','| 批次 | 两次设备时长 ms | 原eligible | 补充审查采用 |','|---|---|---|---|']
    for x in rows:
        r=x['result']
        if r['phase']=='perf':lines.append(f"| {x['directory']} | {', '.join(f'{v:.6f}' for v in r['samples_ms'])} | {r['eligible']} | {x['admitted']} |")
    lines+=['','| S | elapsed cycles/逻辑步 前→后 | 同次NCU推导MHz 前→后 |','|---:|---|---|']
    for r in comparisons:
        cy=r['cycles_per_W'];hz=r['MHz']
        lines.append(f"| {r['sequence']} | {cy[ARMS[0]]:.3f} → {cy[ARMS[1]]:.3f} | {hz[ARMS[0]]:.3f} → {hz[ARMS[1]]:.3f} |")
    lines+=['','归一周期为平均SM elapsed cycles×148/W，W=40ceil(S/256)ceil(S/128)。两个样本不能建立微小差异的统计显著性；同次NCU频率用于解释周期与其设备时长，不可精确套到另一批NSYS最优值。','',
      '## 实际指令与工作量','',
      '完整cubin control=e3a855c31af095b9e9e23e448b8dbce6e166392ea2c9fe35e29eb22b3650a1e2；后移版=a0b1d9a4a22da1262e6eb6c06da3301e49fd8aa0d16c91ea7c6afa6cdc568c50。两个大shape均重新编译且与q8193完整cubin相同；实际NCU中的完整函数机器码再次核验。','',
      'control的QK0等待在0x45a0，PV1从0x45f0的scale copy开始；后移版PV1的四条MMA在0x4780..0x48a0，随后0x48b0保留V释放commit，0x48c0执行QK0等待，0x48e0保留p0 named等待，0x4940才开始QK1 scale copy。QK1完成等待仍在0x4ae0。这是经反汇编确认的程序顺序，不能当作异步MMA的真实执行时间线。','',
      '所有MMA、UTCCP、TMA、P STTM、LDTM、SYNCS、BAR、FENCE及浮点算术静态数量保持。REG128、STACK0、LOCAL0，无LDL/STL；MOV.SPILL和R2UR.FILL各从2增到4，编译器还有其他寄存器/调度调整，所以并非只搬一条机器指令。','',
      '动态MMA ops及tensor指令数在各shape对照完全一致。raw TMEM读仍为27238400/81674240，写为4524979200/40704399360；没有依靠减少矩阵乘或P写入得到结果。H40长度127/129/257/8065/8193、三个seed、两臂共30个worker各20次重复，全部有限且逐位稳定、同输入control逐位相同。此一致性只对诊断版本成立。','',
      '## 依赖与监测范围','',
      'QK0的S0写和scale读，与后续PV1的P1读、O1写及scale copy地址不相交；所有后续QK1可能冲突的操作前仍显式等待QK0。原P/O acquire、score-drain、SMEM consumer release、prologue和persistent边界均保留。设计依据及PTX来源见DESIGN.md；没有删除“看似重复”的两条相互保护的同步。','',
      '原eligible和telemetry保持不变，补充审查单列于observation_review.json。它只处理严格匹配本次有表头空数据行的缺表头记录，或已证明晚于GPU完成边界的缺失查询；真实外部活动不获豁免。采样仍不能证明绝对独占。所有正式批次是否采用均在表中明确列出。','',
      '本轮隔离的是等待放置与重编译后的排程收益，不是softmax数学消融，也不是证明SMEM/HBM带宽上限。解释应结合周期变化、相同实际工作量和后续局部流水采样。']
    (H/'RESULTS.md').write_text('\n'.join(lines)+'\n')
    files=[];excluded=[]
    for f in sorted(H.rglob('*')):
        if not f.is_file() or '__pycache__' in f.parts or f.name=='evidence_manifest.json':continue
        row=dict(path=f.relative_to(H).as_posix(),bytes=f.stat().st_size,sha256=sha(f))
        (excluded if f.suffix=='.nsys-rep' else files).append(row)
    save(H/'evidence_manifest.json',dict(files=files,excluded_remote_retained=excluded,summary_sha256=sha(H/'SUMMARY.json'),report_sha256=sha(H/'RESULTS.md')))
    archive=P/'lp_mma_wait_evidence_v1.tar.gz';assert not archive.exists()
    with tarfile.open(archive,'w:gz') as t:
        for row in files:t.add(H/row['path'],arcname=row['path'],recursive=False)
        t.add(H/'evidence_manifest.json',arcname='evidence_manifest.json')
    print(json.dumps(dict(status=summary['status'],comparisons=comparisons,archive=str(archive),bytes=archive.stat().st_size,sha256=sha(archive),files=len(files)),indent=2))
if __name__=='__main__':main()
