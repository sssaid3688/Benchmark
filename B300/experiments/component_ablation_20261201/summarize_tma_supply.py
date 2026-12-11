"""CPU-only, immutable-input summary of the standalone operand-supply tests."""
from collections import defaultdict
from pathlib import Path
import hashlib,json,statistics,sys
P=Path(__file__).resolve().parent
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def fit(points):
    xm=statistics.mean(x for x,y in points);ym=statistics.mean(y for x,y in points)
    a=sum((x-xm)*(y-ym) for x,y in points)/sum((x-xm)**2 for x,y in points);b=ym-a*xm
    return dict(slope=a,intercept=b,max_abs_residual=max(abs(y-a*x-b) for x,y in points),points=points)
def summarize(h):
    build=json.loads((h/'build_manifest.json').read_text())
    assert all(sha(h/n)==v for n,v in build['files'].items())
    audit=json.loads((h/'static_audit.json').read_text());assert audit['status']=='PASS_ALL_SIX_CONSUMER_CFGS'
    reviewed=json.loads((h/'observation_review.json').read_text());review={r['directory']:r for r in reviewed['rows']}
    smoke=json.loads((h/'smoke_v1/result.json').read_text());matrix=json.loads((h/'matrix_v1/result.json').read_text())
    for name,r,count in [('smoke_v1',smoke,192),('matrix_v1',matrix,360)]:
        assert len(r['rows'])==count and r['binary_sha256']==sha(h/'tma_supply')
        assert review[name]['admitted'] and review[name]['result_sha256']==sha(h/name/'result.json')
        assert sha(h/name/'profile/run.log')==r['log_sha256']
        assert all(x['output_exact'] and x['warmup']==10 and x['unique_sms']==x['grid'] for x in r['rows'])
    groups=defaultdict(list)
    for r in matrix['rows']:
        assert r['pattern']==0 and r['smem']==190464 and r['threads']==512
        groups[r['ts'],r['stages'],r['tma'],r['grid'],r['pool'],r['groups']].append(r)
    points=[]
    for key,rows in sorted(groups.items()):
        assert len(rows)==2 and {r['sample'] for r in rows}=={0,1}
        chosen=min(rows,key=lambda r:max(r['cycles']))
        points.append(dict(zip(('ts','stages','tma','grid','pool','groups'),key)) | dict(
            selected_sample=chosen['sample'],best_max_CTA_cycles=max(chosen['cycles']),
            all_sample_max_CTA_cycles=[max(r['cycles']) for r in rows],
            selected_CTA_min=min(chosen['cycles']),selected_CTA_median=statistics.median(chosen['cycles']),
            allocated_source_bytes=chosen['source_bytes'],logical_source_payload_bytes=chosen['grid']*chosen['pool']*16896))
    curves=[]
    for key in sorted({tuple(r[k] for k in ('ts','stages','tma','grid','pool')) for r in points}):
        selected=[r for r in points if tuple(r[k] for k in ('ts','stages','tma','grid','pool'))==key]
        assert {r['groups'] for r in selected}=={256,1024,4096}
        curves.append(dict(zip(('ts','stages','tma','grid','pool'),key)) | dict(fit=fit([(r['groups'],r['best_max_CTA_cycles']) for r in selected])))
    # The SMEM/TMEM instruction operands do not vary between matched runtime cases.
    for ts in (0,1):
        assert len({tuple(x['descriptors']) for x in matrix['rows'] if x['ts']==ts})==1
    counters=[]
    for f in sorted(h.glob('counter*/result.json')):
        r=json.loads(f.read_text());case=r['rows'][0];v=r['metrics'];n=lambda k:float(v[k].replace(',',''))
        assert r['status']=='PASS_TMA_SUPPLY_COUNTER' and r['binary_sha256']==sha(h/'tma_supply') and r['actual_function_bytes_match']
        assert all(n(k)==val for k,val in r['expected_work'].items())
        assert sha(f.parent/'profile/capture.ncu-rep')==r['report_sha256'] and sha(f.parent/'capture.csv')==r['csv_sha256']
        assert review[f.parent.name]['result_sha256']==sha(f)
        if 'sf32' in h.name:assert r['raw_equals_logical_tma_bytes']
        counters.append(dict(directory=f.parent.name,ts=case['ts'],stages=case['stages'],pool=case['pool'],tma=case['tma'],
            original_eligible=r['eligible'],admitted=review[f.parent.name]['admitted'],review_status=review[f.parent.name]['status'],
            tma_bytes=r['raw_tma_read_bytes'],logical_tma_bytes=r['logical_tma_payload_bytes'],
            dram_bytes=n('dram__bytes.sum'),l2_bytes=n('lts__t_bytes.sum'),l2_hit_pct=n('lts__t_sector_hit_rate.pct'),
            tensor_active_pct=n('sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed'),
            counter_duration_ns=n('gpu__time_duration.sum'),counter_elapsed_cycles=n('sm__cycles_elapsed.avg'),
            full_function_bytes_match=True,expected_work=r['expected_work'],result_sha256=sha(f),report_sha256=r['report_sha256']))
    assert len(counters)==(12 if 'sf32' in h.name else 1)
    r=dict(status='PASS_TMA_SUPPLY_SUMMARY',directory=h.name,binary_sha256=sha(h/'tma_supply'),
        source_sha256=sha(h/'tma_supply.cu'),summary_driver_sha256=sha(Path(__file__)),
        input_sha256={str(f.relative_to(h)):sha(f) for f in [h/'build_manifest.json',h/'static_audit.json',h/'observation_review.json',h/'smoke_v1/result.json',h/'matrix_v1/result.json']},
        points=points,curves=curves,counters=counters,
        timing='Per launch maximum CTA internal clock64 interval, minimum of two launches after 10 warmups. Fit against 256/1024/4096 groups. Startup, output, host loop, launch excluded. Consumer full/empty waits and async MMA/SF completion included. Producer may prefetch before consumer clock start.',
        caution='One B+SF TMA tile per M128N128K128 group; LP-FA4 reuses B for two Q blocks. Independent homogeneous SS/TS, not the full FA dependency graph. Do not add or multiply these slopes to predict full FA latency. NCU covers initialization/output and uses replay; it is not the internal timing sample.')
    (h/'SUMMARY.json').write_text(json.dumps(r,indent=2)+'\n',encoding='utf-8')
    lines=['# TMA 操作数供给微基准','',
      'M128/N128/K128、1CTA MXFP8，每组4条K32 MMA、2次512B SF复制。SS的A来自SMEM；TS的A来自TMEM。B由常驻SMEM或真实二维TMA输入。每种SS/TS和stage组合内，resident/TMA模式使用同一GPU函数机器码，保留producer与consumer的full/empty协议。block512、动态SMEM190464B，寄存器56且无local spill。','',
      '预热10次，正式2次；每次取最慢CTA内部clock64，再取两次最小值。按256/1024/4096组拟合cycles/group，原始周期、样本选择、残差全部保留于SUMMARY.json。计时包括consumer等待和MMA最终完成，不含初始化、输出、host或launch。producer可提前预取首stage；拟合截距不能解释为单条指令延迟。','',
      '| 路径 | stages | 常驻B | TMA pool1 | pool8 | pool64 | pool256 |','|---|---:|---:|---:|---:|---:|---:|']
    for ts in (0,1):
        for s in (1,2,4):
            vals=[]
            for pool,tma in [(1,0),(1,1),(8,1),(64,1),(256,1)]:
                x=next(x for x in curves if (x['ts'],x['stages'],x['grid'],x['pool'],x['tma'])==(ts,s,148,pool,tma))
                vals.append(x['fit']['slope'])
            lines.append('| '+('TS' if ts else 'SS')+f' | {s} | '+' | '.join(f'{v:.3f}' for v in vals)+' |')
    lines+=['','上表单位cycles/K128组，grid148且每CTA实际落在不同SM。grid1结果另存SUMMARY.json。不同stage是不同编译函数；stage对比是整个供数流水配置的效果，不能说只删了一条等待指令。','',
      'SMEM中B已驻留仍有stage/full/empty协议。上表给出每种配置的实测斜率；即使不含softmax，完整供数、stage复用和完成协议仍会拉开与256-cycle纯MMA服务斜率的距离。差值不是某个SMEM或HBM端口的独立服务时间。','',
      '变化输入smoke192条、性能矩阵360条均逐元素精确通过；每次warmup同样校验。变化输入在不同tile使用不同B和SF，使读旧stage错误可被发现。性能模式所有tile数学内容相同而地址变化，避免把输入变化当成供数开销。','',
      '| 路径 | stages | TMA | pool | raw TMA GB | DRAM GB | L2 hit % | 观测审核 |','|---|---:|---:|---:|---:|---:|---:|---|']
    for c in counters:
        lines.append(f"| {'TS' if c['ts'] else 'SS'} | {c['stages']} | {c['tma']} | {c['pool']} | {c['tma_bytes']/1e9:.6f} | {c['dram_bytes']/1e9:.6f} | {c['l2_hit_pct']:.2f} | {c['review_status']} |")
    lines+=['','NCU固定1024组×148CTA，所有捕获实际MMA ops=635655159808、tensor指令606208、SF wavefront1212416；SS的A/B SMEM wavefront各19398656，TS的A为0而B不变。TMA模式303104条TMA；resident为0。全部实际捕获的完整函数字节与编译产物一致。NCU含初始化和输出，且采用3遍replay，不能把其整kernel active百分比直接当成内部循环占比。','',
      'DRAM列为dram__bytes.sum总读写流量，不是纯读流量。pool1的DRAM流量很少且L2总命中约98.5%；已采集的校准版pool256约2.56GB、L2总命中约3.32%，与TMA有效载荷相近。这里仅判断这组捕获的数据来源；两个完整FA shape的Q/K/V重用、调度及缓存行为不同。原监控标签未改写；缺头但可用同一次采样已验证空行格式核验的记录，单独列补充审核，无法核验则保留排除。采样不能保证绝对独占。','',
      '关键限制：微基准每次K128 MMA组都搬一份B/SF；LP-FA4同一K/V tile供两个Q块复用。这里没有完整QK→softmax→PV依赖，不能把2×SS+2×TS斜率相加得出完整FA步长，也不能用pool大小冒充170100或510300 shape。下一步需要匹配B复用再回到两个完整shape验证。']
    if 'sf32' in h.name:
        parent=json.loads((h/'parent_identity.json').read_text());assert parent['status']=='PASS_ALL_SIX_FULL_KERNELS_BYTE_IDENTICAL'
        lines+=['','SF布局校准：16×32字节盒改为32×16，host每tile分配从512B改为1024B，其中只读512B；GPU坐标代码、六个完整GPU函数机器码都与父版本相同。实际TMA读数从每组17408B变成16896B，与16384B的B加512B的SF一致。这说明原始读取量差别与host tensor-map布局相关，不是额外MMA工作；不将raw计数擅自等同逻辑字节。']
    (h/'RESULTS.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(json.dumps(dict(directory=h.name,curves=len(curves),counters=len(counters),counter_admitted=sum(c['admitted'] for c in counters))))
if __name__=='__main__':
    for name in sys.argv[1:]:summarize(P/name)
