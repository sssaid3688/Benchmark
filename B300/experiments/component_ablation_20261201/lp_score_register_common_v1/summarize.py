"""Matched main-kernel time and ordinary counter summary, all samples retained."""
from pathlib import Path
import json
from prepare import sha,save
H=Path(__file__).resolve().parent
gate=json.loads((H/'gate.json').read_text());df=json.loads((H/'dataflow.json').read_text());patch=json.loads((H/'artifacts_v1/manifest.json').read_text())
assert gate['status']=='PASS_SCORE_REGISTER_GATES' and df['status']=='PASS_SCORE_REGISTER_DATAFLOW'
reviews={x['directory']:x for x in json.loads((H/'observation_review.json').read_text())['rows']}
def read(name):
    f=H/name/'result.json';r=json.loads(f.read_text());assert r['worker_sha256']==sha(H/'worker.py')
    assert reviews[name]['admitted'] and reviews[name]['result_sha256']==sha(f),(name,reviews[name])
    assert r['compiled_cubin_sha256']==patch['parent_cubin_sha256'] and r['source_manifest_sha256']==patch['source_manifest_sha256']
    return r
TC='sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed';TM='sm__mem_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'
pairs=[];raws=[]
for s in (170100,510300):
    c1=40*((s+255)//256);w=c1*((s+127)//128);removed=512*(w-c1)
    by={}
    for policy in ('skip','execute'):
        for arm in ('reload','resident'):
            perf=read(f'perf_{arm}_{policy}_{s}_v1');counter=read(f'counters_{arm}_{policy}_{s}_v1')
            assert perf['warmup']==counter['warmup']==10 and len(perf['samples_ms'])==2
            assert perf['selected_cubin_sha256']==counter['selected_cubin_sha256']==gate['cases'][arm+'/'+policy]['selected_cubin_sha256']
            assert counter['actual_full_function_bytes_match'] and counter['selected_source_matches']
            x=dict(shape=[1,40,s,128],arm=arm,policy=policy,samples_ms=perf['samples_ms'],best_ms=min(perf['samples_ms']),cycles_per_W=counter['cycles_per_W'],MHz=counter['MHz'],
                tensor_active_pct=float(counter['metrics'][TC]),tmem_active_pct=float(counter['metrics'][TM]),raw_reads=counter['raw_reads'],raw_writes=counter['raw_writes'],
                perf_result_sha256=sha(H/f'perf_{arm}_{policy}_{s}_v1/result.json'),counter_result_sha256=sha(H/f'counters_{arm}_{policy}_{s}_v1/result.json'),
                perf_original_eligible=perf['eligible'],counter_original_eligible=counter['eligible'],counter_report_sha256=counter['report_sha256'])
            by[arm,policy]=x;raws.append(x)
        a,b=[by[arm,policy] for arm in ('reload','resident')]
        assert a['raw_reads']-b['raw_reads']==removed,(s,policy,a['raw_reads']-b['raw_reads'],removed)
        assert a['raw_writes']==b['raw_writes']
        pairs.append(dict(shape=[1,40,s,128],policy=policy,before=a,after=b,time_reduction_pct=100*(1-b['best_ms']/a['best_ms']),
            cycle_reduction_pct=100*(1-b['cycles_per_W']/a['cycles_per_W']),removed_raw_read_count=removed,logical_removed_score_bytes=131072*(w-c1)))
    for arm in ('reload','resident'):
        a,b=[by[arm,policy] for policy in ('skip','execute')]
        assert b['raw_reads']-a['raw_reads']==b['raw_writes']-a['raw_writes']==removed
result=dict(status='PASS_COMMON_SCORE_LOAD_MATCHED_RESULTS',pairs=pairs,cases=raws,worker_sha256=sha(H/'worker.py'),summary_driver_sha256=sha(__file__),
    source_manifest_sha256=patch['source_manifest_sha256'],patch_manifest_sha256=sha(H/'artifacts_v1/manifest.json'),gate_sha256=sha(H/'gate.json'),dataflow_sha256=sha(H/'dataflow.json'),
    interpretation='Only one mode immediate byte differs within each O policy; same instruction words, schedule and resources otherwise. Resident skips score loading plus its address/routing block (4 LDTM.x32, 4 R2UR, 54 moves), preserves 128 ADD/64 pack. Both modes are intentionally incorrect FA; common softmax192 budget differs from original176. NCU cycles/MHz and NSYS time are separate captures.')
save(H/'SUMMARY.json',result)
lines=['# LP-FA4：保留 ADD/pack 的 score 读取路径隔离','',
    '两个目标shape均完成，分别固定O全跳过和全执行。每批预热10次、正式2次，取NSYS主kernel设备时长最小值，全部样本保留。独立NCU提供周期和工作量；不把其频率绑定到NSYS最优样本。','',
    '| Shape | O | 重载 score ms | 驻留 score ms | 时延减少 | cycles/步 前→后 | 周期减少 | TC active 前→后 |','|---|---|---:|---:|---:|---|---:|---|']
for x in pairs:
    a=x['before'];b=x['after'];lines.append(f"| {tuple(x['shape'])} | {x['policy']} | {a['best_ms']:.6f} | {b['best_ms']:.6f} | {x['time_reduction_pct']:.3f}% | {a['cycles_per_W']:.3f} → {b['cycles_per_W']:.3f} | {x['cycle_reduction_pct']:.3f}% | {a['tensor_active_pct']:.2f}% → {b['tensor_active_pct']:.2f}% |")
lines+=['','正数表示减少，负数表示变慢。W=40×ceil(S/256)×ceil(S/128)，elapsed cycles/步=SM平均elapsed cycles×148/W，不能当某条指令延迟。','',
    '| S / O | 重载两个样本 ms | 驻留两个样本 ms | NCU MHz 前→后 | TMEM active 前→后 |','|---|---|---|---|---|']
for x in pairs:
    a=x['before'];b=x['after'];lines.append(f"| {x['shape'][2]} / {x['policy']} | {a['samples_ms']} | {b['samples_ms']} | {a['MHz']:.2f} → {b['MHz']:.2f} | {a['tmem_active_pct']:.2f}% → {b['tmem_active_pct']:.2f}% |")
lines+=['','## 对照具体改了什么','',
    '两臂共用同一个编译函数，只修改一个mode常量的字节。所有其他指令、PC、控制字段、寄存器与SMEM配置完全相同。重载每步获取当前QK score；驻留保留首轮真实读取/exp的128个值，随后每步对每个值加1、转换成FP8并写P。首轮sum/max保留，稳态scale为1。两臂都不是正确FA。','',
    '被跳过的块包含4条LDTM.x32、4条地址R2UR和54条寄存器路由MOV/IMAD.MOV；不能将收益称为四条LDTM纯服务时间。128条ADD、64条pack、全部P store、S/P/O/stats协议和MMA都在该块之外，未被编译器删除。','',
    '最初176寄存器的驻留实现出现16B stack与local访问，已拒绝作性能对照并保留现场。本共用函数把两臂softmax寄存器都设为192，correction64、other64，静态REG128、STACK0、LOCAL0，无LDL/STL。它是匹配诊断配置，不能把此处重载/驻留差值直接套到原生176寄存器完整FA。','',
    'O skip/execute各只改两个guard的谓词字节；各自64个FMUL2、8个LDTM.x16、8个STTM.x16及后续release均保留。所有模式的完整当前shape编译cubin与共同母本精确一致，NCU实际加载函数再独立核对。','',
    '## 值初始化、实际工作和稳定性','',
    'CPU数据流证明首轮128个exp值初始化了全部驻留score；每轮每个值恰好一次ADD、一次转换、一次P写回，下一轮寄存器到元素映射相同。两处等待进入/绕过的32种跨两轮路径检查通过，慢等待不会消费或覆盖活的score值。该归纳不依赖未定义寄存器内容。','',
    '8个小shape worker（8193全部模式×O策略，加8065 seed13两臂）各20次逐位重复通过，全部输出有限；重载的8193摘要与原whole-oneadd母本相同；每臂O native/skip/execute输出摘要相同。两臂使用相同输入生成代码、shape/seed/版本，小shape输入哈希逐项匹配。驻留版不与正常FA golden比较。','',
    '两个大shape、两O策略的MMA ops与tensor指令相同。删除score路径的raw TMEM读数恰好减少512×(W−40×ceil(S/256))；逻辑载荷为131072×(W−40×ceil(S/256))字节。TMEM写数保持；O全执行相对全跳过的读写增量也各等于该raw数量。比例256在这个差分模型中得到验证，不泛化成所有TMEM计数的单位。','',
    '原始进程监控标签保留；需要补充空行格式审核的记录单独标注，全部正式比较必须通过原监控或同次采样格式核验。没有更改GPU clock/power或控制其他任务。','',
    '## 解释限制','',
    '该实验补上constant-P宽删除缺少的对照：ADD和pack现在确实完整保留。但驻留引入跨迭代的数据依赖和不同的score数值；即使指令和MMA工作保持，频率、功耗及调度也可改变。它量化这套共用配置的score读取路径影响，不证明TMEM饱和，也不能把与其他消融的收益相加。不同O策略揭示重叠关系，后续应结合完整FA原生流水证据解释。']
(H/'RESULTS.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
print(json.dumps(dict(status=result['status'],pairs=[{k:x[k] for k in ('shape','policy','time_reduction_pct','cycle_reduction_pct','removed_raw_read_count')} for x in pairs]),indent=2))
