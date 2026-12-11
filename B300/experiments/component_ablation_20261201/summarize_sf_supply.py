"""Summarize matched runtime SF controls; all raw samples remain untouched."""
from collections import defaultdict
import hashlib,json,statistics,subprocess,sys
from pathlib import Path
P=Path(__file__).resolve().parent;sys.path.insert(0,str(P))
from prepare_ordinary_counter_run import read_raw_csv
from prepare_recompiled_corr_policy import parse_sections,encode
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()

def fit(points):
    xm=statistics.mean(x for x,y in points);ym=statistics.mean(y for x,y in points)
    a=sum((x-xm)*(y-ym) for x,y in points)/sum((x-xm)**2 for x,y in points);b=ym-a*xm
    return dict(slope=a,intercept=b,max_abs_residual=max(abs(y-a*x-b) for x,y in points),points=points)

def summarize(h):
    destination='destination' in h.name;modes=(0,1,3) if destination else (0,1)
    build=json.loads((h/'build_manifest.json').read_text());assert all(sha(h/k)==v for k,v in build['files'].items())
    cfg=json.loads((h/'control_flow_review.json').read_text());assert cfg['status']=='PASS_ALL_TIMED_CONTROL_FLOW_PATHS'
    smoke=json.loads((h/'smoke_v1/result.json').read_text());matrix=json.loads((h/'matrix_v1/result.json').read_text())
    assert smoke['status']==matrix['status']=='PASS' and smoke['eligible'] and matrix['eligible']
    assert smoke['binary_sha256']==matrix['binary_sha256']==sha(h/'mma_supply')
    assert len(smoke['rows'])==(384 if destination else 288) and len(matrix['rows'])==(576 if destination else 384)
    points=[];groups=defaultdict(list)
    for r in matrix['rows']:
        assert r['output_exact'] and r['unique_sms']==r['grid'] and r['warmup']==10
        groups[r['ts'],r['sf_mode'],r['grid'],r['smem'],r['batch'],r['iterations']].append(r)
    # Descriptor identity is checked across all matched mode/input/batch runs.
    for ts in (0,1):
        descs={tuple(x['descriptors']) for x in matrix['rows'] if x['ts']==ts};assert len(descs)==1
    for (ts,mode,grid,smem,batch,it),rows in sorted(groups.items()):
        assert len(rows)==2;chosen=min(rows,key=lambda x:max(x['cycles']))
        points.append(dict(ts=ts,mode=mode,grid=grid,smem=smem,batch=batch,iterations=it,selected_sample=chosen['sample'],
            best_max_CTA_cycles=max(chosen['cycles']),all_sample_max_CTA_cycles=[max(x['cycles']) for x in rows],
            selected_CTA_min=min(chosen['cycles']),selected_CTA_median=statistics.median(chosen['cycles'])))
    curves=[]
    for ts in (0,1):
        for grid in (1,148):
            for smem in (33920,190464):
                for mode in modes:
                    fs=[]
                    for b in (1,4,16,64):
                        selected=[r for r in points if (r['ts'],r['mode'],r['grid'],r['smem'],r['batch'])==(ts,mode,grid,smem,b)]
                        fs.append(dict(batch=b,iterations_fit=fit([(x['iterations'],x['best_max_CTA_cycles']) for x in selected])))
                    curves.append(dict(ts=ts,mode=mode,grid=grid,smem=smem,batch_fits=fs,batch4_16_64_fit=fit([(x['batch'],x['iterations_fit']['slope']) for x in fs if x['batch']>=4])))
    funcs=parse_sections((h/'sass.txt').read_text());counters=[]
    for ts,arm in enumerate(('ss','ts')):
        for mode in modes:
            d=h/f"counter_{arm}_{ {0:'resident',1:'refresh',3:'scratch'}[mode]}_v1"
            with (d/'capture.csv').open('w') as f:subprocess.run(['/opt/nvidia/nsight-compute/2025.3.1/ncu','--import',str(d/'profile/capture.ncu-rep'),'--page','raw','--csv','--print-units','base'],stdout=f,check=True)
            r=json.loads((d/'result.json').read_text());assert r['status']=='PASS' and r['binary_sha256']==sha(h/'mma_supply')
            assert r['rows'][0]['ts']==ts and r['rows'][0]['sf_mode']==mode
            v,u=read_raw_csv(d/'capture.csv');n=lambda k:float(v[k].replace(',',''))
            expected={'sm__ops_path_tensor_op_utcqmma_src_fp8_dst_fp32_sparsity_off.sum':2*128**3*32*16*148,
                'sm__inst_executed_pipe_tensor.sum':4*32*16*148,'l1tex__data_pipe_tc_wavefronts_mem_shared_op_utccp.sum':(0 if mode==0 else 8*32*16*148),
                'l1tex__data_pipe_tc_wavefronts_mem_shared_op_utcmma_matrix_a.sum':(0 if ts else 128*32*16*148),
                'l1tex__data_pipe_tc_wavefronts_mem_shared_op_utcmma_matrix_b_scope_1cta.sum':128*32*16*148,
                'profiler__replayer_passes':3,'launch__grid_size':148,'launch__block_size':512,'launch__shared_mem_per_block_static':0,
                'launch__shared_mem_per_block_dynamic':190464,'launch__shared_mem_per_block_driver':1024}
            assert all(n(k)==x for k,x in expected.items()),{k:(n(k),x) for k,x in expected.items() if n(k)!=x}
            name=next(k for k in funcs if f'ILb{ts}E' in k);words=encode(funcs[name]);rep=d/'profile/capture.ncu-rep';assert rep.read_bytes().count(words)==1
            counters.append(dict(ts=ts,mode=mode,result_sha256=sha(d/'result.json'),csv_sha256=sha(d/'capture.csv'),report_sha256=sha(rep),
                function_sha256=hashlib.sha256(words).hexdigest(),full_function_bytes_match=True,expected=expected,metrics=v,units=u,
                eligible=r['eligible'],observation=r['observation'],role='Work and binary identity only; no performance claim based on NCU duration.'))
    comparisons=[]
    for ts in (0,1):
        cs=[x for x in curves if (x['ts'],x['grid'],x['smem'])==(ts,148,190464)]
        base=next(x for x in cs if x['mode']==0)['batch4_16_64_fit']
        for x in cs:
            f=x['batch4_16_64_fit'];comparisons.append(dict(ts=ts,mode=x['mode'],service_cycles=f['slope'],batch_fixed_cycles=f['intercept'],
                service_delta_cycles=f['slope']-base['slope'],batch_fixed_delta_cycles=f['intercept']-base['intercept']))
    result=dict(status='PASS_MATCHED_SF_SUPPLY',directory=h.name,binary_sha256=sha(h/'mma_supply'),source_sha256=sha(h/'mma_supply.cu'),
        build_manifest_sha256=sha(h/'build_manifest.json'),static_audit_sha256=sha(h/'static_audit.json'),control_flow_review_sha256=sha(h/'control_flow_review.json'),
        smoke_sha256=sha(h/'smoke_v1/result.json'),matrix_sha256=sha(h/'matrix_v1/result.json'),points=points,curves=curves,comparisons=comparisons,counters=counters,
        note='Modes share the same machine code within each SS/TS kernel. Runtime branch selects SF copy/address. Non-target register allocation, all MMA, completion, resource config, descriptors remain common. Non-target instructions are not NOP-patched.',
        timing='10 warmups, 2 formal per config. Per launch maximum CTA clock64 interval; take minimum launch. Fit iteration slopes then batch4/16/64 service curve; all samples retained.')
    (h/'SUMMARY.json').write_text(json.dumps(result,indent=2)+'\n')
    lines=['# 单CTA SF供给：'+('复制目的地址对照' if destination else '常驻与每组刷新'),'',
      '所有模式使用同一SS或TS函数机器码，runtime开关控制目标SF路径。MMA都是M128×N128×K128、1CTA MXFP8，每组四条K32指令；不是完整FA。动态SMEM190464B，block512，grid148使用148个不同SM；另测grid1及33920B以验证资源条件。','',
      '预热10次、正式2次，取每个launch最慢CTA的内部周期，再取两次最小值。先按8/32/128个iteration拟合，再按batch4/16/64拟合服务斜率与固定项。clock64只围住MMA/SF提交及最后完成等待，不含初始化、输出校验、host或launch。固定项不是某条指令的独立延迟。','',
      '| 输入路径 | SF模式 | 连续服务 cycles/K128 | 每批固定项 cycles | 相对常驻的服务周期增量 |','|---|---|---:|---:|---:|']
    names={0:'常驻',1:'每组刷新live SF',3:'每组复制至scratch'}
    for x in comparisons:lines.append(f"| {'TS' if x['ts'] else 'SS'} | {names[x['mode']]} | {x['service_cycles']:.3f} | {x['batch_fixed_cycles']:.3f} | {x['service_delta_cycles']:.3f} |")
    lines+=['',f"smoke正式记录{len(smoke['rows'])}条、矩阵正式记录{len(matrix['rows'])}条，所有输出与host逐元素精确一致，所有warmup也校验。smoke包含交替SF验证，交替组实际使用不同scale。"+(" scratch模式还在计时外检查全部scratch目标word。" if destination else ''),'',
      '反汇编核对每组4条MMA、目标路径2条4x32dp128bit UTCCP，完成等待和资源共用；无local spill。额外CFG审查遍历到函数尾部的trywait/nanosleep慢路径，不把它漏出计时解释。初始化后的SF源SMEM只读；live/scratch地址均避开累加器和TS A。','',
      '每次counter的MMA ops=317827579904、tensor指令=303104。SS的MMA A/B各9699328个raw SMEM wavefront，TS的A为0、B为9699328；所有模式相同。SF-copy wavefront从常驻0变成刷新606208，正好是每组8个wavefront，即两次512B源读取。全部NCU实际加载函数字节与编译结果一致、3 passes。','',
      '短NCU捕获有的监控eligible=false（进程不足2秒或采样不足），原标签保留；它们只用于工作量/机器码身份核验。清洁周期来自已通过原监控的matrix，不能用NCU整kernel active比例代替内部loop占比。未修改clock/power或操作其他任务。','',
      '因解释：这条曲线刻画操作数预驻留、单一MMA累加链的供给。SF刷新有目标地址运算和路径指令；同一机器码避免重编译寄存器差异，但测到的增量仍是整个SF发布路径，不是单条UTCCP纯延迟。它不能直接量化完整LP流水中被覆盖的比例，也不能把局部成本线性加到两个FA shape的时延上。']
    (h/'RESULTS.md').write_text('\n'.join(lines)+'\n')
    print(json.dumps(dict(directory=h.name,status=result['status'],comparisons=comparisons),indent=2))

if __name__=='__main__':
    for n in sys.argv[1:]:summarize(P/n)
