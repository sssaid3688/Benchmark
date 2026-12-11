"""Require paired work and observations before presenting max ablations."""
import json
from prepare import H,ARMS,sha,save
gate=json.loads((H/'gate.json').read_text());assert gate['status']=='PASS_ROWMAX_GATES'
pm=json.loads((H/'artifacts_v1/manifest.json').read_text());df=json.loads((H/'dataflow.json').read_text());assert df['status']=='PASS_ROWMAX_DATAFLOW'
reviews={x['directory']:x for x in json.loads((H/'observation_review.json').read_text())['rows']}
def read(name):
    f=H/name/'result.json';r=json.loads(f.read_text());review=reviews[name]
    assert review['admitted'] and review['result_sha256']==sha(f),(name,review)
    assert r['worker_sha256']==sha(H/'worker.py') and r['same_common_control']
    assert r['compiled_cubin_sha256']==pm['parent_cubin_sha256'] and r['source_manifest_sha256']==pm['source_manifest_sha256']
    return r
TC='sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed';TM='sm__mem_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'
cases=[];comparisons=[]
for s in (170100,510300):
    w=40*((s+255)//256)*((s+127)//128);first=40*((s+255)//256);by={}
    for policy in ('skip','execute'):
        for arm in ARMS:
            pn=f'perf_{arm}_{policy}_{s}_v1';cn=f'counters_{arm}_{policy}_{s}_v1';p=read(pn);c=read(cn)
            assert p['warmup']==c['warmup']==10 and len(p['samples_ms'])==2
            assert p['selected_cubin_sha256']==c['selected_cubin_sha256']==gate['cases'][arm+'/'+policy]['selected_cubin_sha256']
            assert c['actual_full_function_bytes_match'] and c['selected_source_matches']
            x=dict(shape=[1,40,s,128],arm=arm,policy=policy,samples_ms=p['samples_ms'],best_ms=min(p['samples_ms']),cycles_per_W=c['cycles_per_W'],MHz=c['MHz'],
                tensor_active_pct=float(c['metrics'][TC]),tmem_active_pct=float(c['metrics'][TM]),raw_reads=c['raw_reads'],raw_writes=c['raw_writes'],
                perf_live_bytes=p['capture_entry_live_allocation_bytes'],counter_live_bytes=c['capture_entry_live_allocation_bytes'],perf_reserved_bytes=p['capture_entry_reserved_bytes'],counter_reserved_bytes=c['capture_entry_reserved_bytes'],
                perf_result_sha256=sha(H/pn/'result.json'),counter_result_sha256=sha(H/cn/'result.json'),perf_original_eligible=p['eligible'],counter_original_eligible=c['eligible'])
            by[arm,policy]=x;cases.append(x)
        reference=by['max_keep',policy]
        for key in ('perf_live_bytes','counter_live_bytes'):
            assert len({by[arm,policy][key] for arm in ARMS})==1,(s,policy,key,[by[arm,policy][key] for arm in ARMS])
        assert all(by[arm,policy]['raw_reads']==reference['raw_reads'] and by[arm,policy]['raw_writes']==reference['raw_writes'] for arm in ARMS)
        for name,before,after in [('scalar_max','max_keep','scalar_off'),('hardware_max','scalar_off','plain_load'),('all_steady_max','max_keep','plain_load')]:
            a,b=by[before,policy],by[after,policy]
            comparisons.append(dict(shape=a['shape'],policy=policy,component=name,before=a,after=b,
                time_reduction_pct=100*(1-b['best_ms']/a['best_ms']),cycle_reduction_pct=100*(1-b['cycles_per_W']/a['cycles_per_W'])))
    for arm in ARMS:
        a,b=by[arm,'skip'],by[arm,'execute'];assert b['raw_reads']-a['raw_reads']==b['raw_writes']-a['raw_writes']==512*(w-first)
r=dict(status='PASS_ROWMAX_MATCHED_RESULTS',cases=cases,comparisons=comparisons,worker_sha256=sha(H/'worker.py'),summarizer_sha256=sha(__file__),
    source_manifest_sha256=pm['source_manifest_sha256'],patch_manifest_sha256=sha(H/'artifacts_v1/manifest.json'),gate_sha256=sha(H/'gate.json'),dataflow_sha256=sha(H/'dataflow.json'),review_sha256=sha(H/'observation_review.json'),
    scope='Common frozen first maximum, fixed O policy, original binary schedule. Steady scalar max and LD.RED hardware reduction isolated. Not correct FA or a measurement of native max-output dependency latency.')
save(H/'SUMMARY.json',r)
lines=['# LP-FA4 row_max：两个H40 shape的独立删除对照','',
    '每批预热10次、正式2次；NSYS主kernel设备时长取最小值，全部样本保留。独立NCU提供周期与工作量，不能把其频率绑定到NSYS最优样本。正收益为时延/周期减少，负值为变慢。','',
    '| Shape | O | 保留max ms | 关闭3条标量max ms | 再关闭LD.RED归约 ms | 全部稳态max：时延减少 | 全部稳态max：周期减少 |',
    '|---|---|---:|---:|---:|---:|---:|']
for s in (170100,510300):
    for policy in ('skip','execute'):
        xs=[next(x for x in cases if x['shape'][2]==s and x['policy']==policy and x['arm']==a) for a in ARMS]
        q=next(x for x in comparisons if x['shape'][2]==s and x['policy']==policy and x['component']=='all_steady_max')
        lines.append(f"| (1,40,{s},128) | {policy} | {xs[0]['best_ms']:.6f} | {xs[1]['best_ms']:.6f} | {xs[2]['best_ms']:.6f} | {q['time_reduction_pct']:.3f}% | {q['cycle_reduction_pct']:.3f}% |")
lines+=['','| S / O | 单独删除 | 时延减少 | 周期减少 |','|---|---|---:|---:|']
for x in comparisons:
    if x['component']!='all_steady_max':lines.append(f"| {x['shape'][2]} / {x['policy']} | {x['component']} | {x['time_reduction_pct']:.3f}% | {x['cycle_reduction_pct']:.3f}% |")
lines+=['','## 全部样本与计数器','',
    '| S / O | 臂 | 两次主kernel ms | cycles/W | NCU MHz | TC active | TMEM active |','|---|---|---|---:|---:|---:|---:|']
for x in cases:lines.append(f"| {x['shape'][2]} / {x['policy']} | {x['arm']} | {x['samples_ms']} | {x['cycles_per_W']:.3f} | {x['MHz']:.2f} | {x['tensor_active_pct']:.2f}% | {x['tmem_active_pct']:.2f}% |")
lines+=['','W=40×ceil(S/256)×ceil(S/128)。cycles/W=平均SM elapsed cycles×148/W；不是单条指令延迟。三臂MMA ops/指令与raw TMEM读写全部相同。O全执行相对跳过的读、写增量各为512×(W−40×ceil(S/256))原始计数单位，符合指定条件体的差分模型。','',
    '## 改动与边界','',
    '三臂共用原生LD.RED完整编译函数和首轮max冻结出口。max_keep保留4次LD.RED.x32及3条标量max；scalar_off只将3条标量max改NOP；plain_load再将4次LD.RED换成相同目的寄存器、同地址、同宽的普通load。全部其他机器字、PC、资源及调度字段不变。没有编译器删除后续exp、row_sum、FP8转换、存储或MMA。原masked首轮max仍保留。','',
    '12个小shape worker每个20次重复且三臂/三O策略逐位一致；两个大shape也逐位对照同次输入max_keep输出。所有诊断版本均检查有限性；这不表示它们是正确FA。完整CFG验证缺失的max值在重新定义前不会被读取，详细初始化/慢等待/persistent重入证明见dataflow.json。','',
    '共同冻结max出口切断了原生max到exp/重缩放的数值依赖。NOP保留原排程，所以结果仅说明此共同控制下的执行负担，不能证明原生max依赖延迟为零，也不能外推为重新排程的最大收益。两次样本不足以给出统计显著性，微小正负变化不应解释为稳定加速。','',
    '原始进程采样标签保留；补充空行格式核验单独记录。未调整GPU clock/power，没有操作其他任务。']
(H/'RESULTS.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
print(json.dumps(dict(status=r['status'],all_max=[{k:x[k] for k in ('shape','policy','time_reduction_pct','cycle_reduction_pct')} for x in comparisons if x['component']=='all_steady_max']),indent=2))
