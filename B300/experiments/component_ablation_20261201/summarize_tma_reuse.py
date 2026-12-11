"""CPU-only analysis of same-code B reuse1/2 controls."""
from collections import defaultdict
from pathlib import Path
import hashlib,json,statistics,sys
from summarize_tma_supply import fit
P=Path(__file__).resolve().parent;H=P/(sys.argv[1] if len(sys.argv)>1 else 'lp_1cta_tma_reuse_cpu_v1')
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
build=json.loads((H/'build_manifest.json').read_text());assert all(sha(H/n)==v for n,v in build['files'].items())
assert json.loads((H/'static_audit.json').read_text())['status']=='PASS_ALL_SIX_CONSUMER_CFGS'
review={r['directory']:r for r in json.loads((H/'observation_review.json').read_text())['rows']}
for name,count in [('smoke_v1',384),('matrix_v1',720)]:
    r=json.loads((H/name/'result.json').read_text())
    assert len(r['rows'])==count and review[name]['admitted'] and review[name]['result_sha256']==sha(H/name/'result.json')
    assert r['binary_sha256']==sha(H/'tma_supply') and sha(H/name/'profile/run.log')==r['log_sha256']
    assert all(x['output_exact'] and x['warmup']==10 and x['unique_sms']==x['grid'] for x in r['rows'])
matrix=r;grouped=defaultdict(list)
keys=('ts','stages','tma','grid','pool','reuse','groups')
for x in matrix['rows']:
    assert x['pattern']==0 and x['smem']==190464 and x['threads']==512
    grouped[tuple(x[k] for k in keys)].append(x)
points=[]
for key,rows in sorted(grouped.items()):
    assert len(rows)==2 and {r['sample'] for r in rows}=={0,1}
    selected=min(rows,key=lambda x:max(x['cycles']))
    points.append(dict(zip(keys,key))|dict(selected_sample=selected['sample'],best_max_CTA_cycles=max(selected['cycles']),
        all_sample_max_CTA_cycles=[max(x['cycles']) for x in rows],selected_CTA_min=min(selected['cycles']),selected_CTA_median=statistics.median(selected['cycles'])))
curves=[]
for key in sorted({tuple(x[k] for k in keys[:-1]) for x in points}):
    selected=[x for x in points if tuple(x[k] for k in keys[:-1])==key]
    assert {x['groups'] for x in selected}=={256,1024,4096}
    f=fit([(x['groups'],x['best_max_CTA_cycles']) for x in selected])
    curves.append(dict(zip(keys[:-1],key))|dict(fit=f,cycles_per_K128_MMA_group=f['slope']/key[-1]))
for ts in (0,1):assert len({tuple(x['descriptors']) for x in matrix['rows'] if x['ts']==ts})==1
counters=[]
for f in sorted(H.glob('counter*/result.json')):
    r=json.loads(f.read_text());row=r['rows'][0];v=r['metrics'];n=lambda k:float(v[k].replace(',',''))
    assert r['status']=='PASS_TMA_SUPPLY_COUNTER' and r['binary_sha256']==sha(H/'tma_supply') and r['actual_function_bytes_match'] and r['raw_equals_logical_tma_bytes']
    assert all(n(k)==x for k,x in r['expected_work'].items())
    assert sha(f.parent/'profile/capture.ncu-rep')==r['report_sha256'] and sha(f.parent/'capture.csv')==r['csv_sha256']
    assert review[f.parent.name]['result_sha256']==sha(f)
    counters.append(dict(directory=f.parent.name,**{k:row[k] for k in ('ts','stages','tma','pool','reuse')},
        expected_work=r['expected_work'],tma_bytes=r['raw_tma_read_bytes'],dram_bytes=n('dram__bytes.sum'),
        l2_bytes=n('lts__t_bytes.sum'),l2_hit_pct=n('lts__t_sector_hit_rate.pct'),
        counter_duration_ns=n('gpu__time_duration.sum'),counter_elapsed_cycles=n('sm__cycles_elapsed.avg'),
        tensor_active_pct=n('sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'),
        original_eligible=r['eligible'],admitted=review[f.parent.name]['admitted'],review_status=review[f.parent.name]['status'],
        function_sha256=r['function_sha256'],result_sha256=sha(f),report_sha256=r['report_sha256']))
assert len(counters)==18
for ts in (0,1):
    for pool,tma in ((1,0),(1,1),(256,1)):
        a,b=[next(x for x in counters if (x['ts'],x['stages'],x['pool'],x['tma'],x['reuse'])==(ts,4,pool,tma,q)) for q in (1,2)]
        assert a['function_sha256']==b['function_sha256'] and a['tma_bytes']==b['tma_bytes']
        for k in ['sm__inst_executed_pipe_tensor.sum','sm__ops_path_tensor_op_utcqmma_src_fp8_dst_fp32_sparsity_off.sum','l1tex__data_pipe_tc_wavefronts_mem_shared_op_utccp.sum','l1tex__data_pipe_tc_wavefronts_mem_shared_op_utcmma_matrix_a.sum','l1tex__data_pipe_tc_wavefronts_mem_shared_op_utcmma_matrix_b_scope_1cta.sum']:
            assert a['expected_work'][k]*2==b['expected_work'][k]
result=dict(status='PASS_MATCHED_TMA_REUSE',binary_sha256=sha(H/'tma_supply'),source_sha256=sha(H/'tma_supply.cu'),
    summary_driver_sha256=sha(Path(__file__)),points=points,curves=curves,counters=counters,
    timing='Minimum of two per-launch maximum CTA clock64 intervals, 10 warmups. Slope over 256/1024/4096 B stages; divide by reuse for cycles per K128 MMA group. No launch/host/output/init in measured interval; producer can prefetch before start.',
    interpretation='Same function code within each SS/TS and stage count; runtime reuse1/2. Two observable independent accumulators. TMA unchanged, MMA/SF dynamic counts double. Homogeneous SS/TS only; no FA score/P/O dependencies. No direct full-FA speedup attribution.')
(H/'SUMMARY.json').write_text(json.dumps(result,indent=2)+'\n')
lines=['# B/SF 供数复用一次与两次：相同机器码配对','',
    '两种runtime模式使用同一函数：一份B/SF通过TMA到达stage，reuse=1计算一份独立累加器，reuse=2计算两份；后者完成后才释放stage。所有累加器结果完整输出校验。A值相同、实际MMA A读取次数翻倍；每组MMA的两次SF复制也保留。寄存器由函数共用，无local spill，动态SMEM190464B、block512。','',
    '下面单位为拟合cycles/K128 MMA组（每个B stage的周期斜率除以复用次数）。grid148，每CTA实际使用不同SM；grid1及全部原始样本、截距、拟合残差另存SUMMARY.json。10次预热、2次正式，先取每次最慢CTA内部clock64，再取两次最小值；不包含host/launch、初始化、输出校验。','',
    '| 路径 | stage | B 来源 | reuse1 | reuse2 | 每MMA组周期减少 |','|---|---:|---|---:|---:|---:|']
comparisons=[]
for ts in (0,1):
    for stage in (1,2,4):
        for pool,tma,label in [(1,0,'常驻SMEM'),(1,1,'TMA pool1'),(256,1,'TMA pool256')]:
            pair=[next(x for x in curves if (x['ts'],x['stages'],x['grid'],x['pool'],x['tma'],x['reuse'])==(ts,stage,148,pool,tma,q)) for q in (1,2)]
            a,b=[x['cycles_per_K128_MMA_group'] for x in pair];reduction=100*(1-b/a)
            comparisons.append(dict(ts=ts,stage=stage,pool=pool,tma=tma,before=a,after=b,reduction_pct=reduction))
            lines.append(f"| {'TS' if ts else 'SS'} | {stage} | {label} | {a:.3f} | {b:.3f} | {reduction:.3f}% |")
lines+=['','384条smoke、720条性能矩阵正式记录逐元素精确通过；每次warmup也校验。变化输入按tile切换B和SF，覆盖stage与phase复用。未启动第二个并行GPU实验、未调整clock/power或控制其他进程。','',
    '普通NCU固定1024个B stage×148CTA。reuse1/2的MMA指令为606208/1212416，FP8 ops为635655159808/1271310319616，SF wavefront为1212416/2424832。SS MMA A/B读计数、TS MMA B读计数恰好翻倍，TS A的SMEM读仍为0。TMA仍是303104条、2560622592B；常驻模式两者为0。18份报告的实际完整函数字节匹配，stage4的配对函数字节相同。','',
    '| 路径 | stage | TMA | pool | reuse | DRAM GB | L2 hit % | 观测审核 |','|---|---:|---:|---:|---:|---:|---:|---|']
for x in counters:lines.append(f"| {'TS' if x['ts'] else 'SS'} | {x['stages']} | {x['tma']} | {x['pool']} | {x['reuse']} | {x['dram_bytes']/1e9:.6f} | {x['l2_hit_pct']:.2f} | {x['review_status']} |")
lines+=['','DRAM列为dram__bytes.sum总读写流量，不是纯读流量。NCU为3遍replay且包含初始化和输出；原始观测标签保留。补充空行格式审核仍不足的counter只用于工作量和代码身份，不用其duration或active作为干净性能样本。干净内部周期来自通过监控的matrix。','',
    '限制：只匹配B复用次数，仍缺少完整FA的QK→softmax→PV和O依赖。reuse2与reuse1的MMA总工作量不同，表中是按每组MMA归一后的供数吞吐，不是相同数学工作被删除的FA加速比。不能把2×SS+2×TS斜率相加，宣称完整FA必然达到该上限。']
(H/'RESULTS.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
print(json.dumps(dict(status=result['status'],comparisons=comparisons,counter_admitted=sum(c['admitted'] for c in counters)),indent=2))
