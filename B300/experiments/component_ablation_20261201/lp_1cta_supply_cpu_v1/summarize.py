"""CPU-only analysis; keep complete measurements and timing units explicit."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import statistics
import sys
import tarfile
from audit import H,sha,audit,parse_sections,encode
sys.path.insert(0,str(H.parent))
from prepare_ordinary_counter_run import read_raw_csv

def fit(points):
    x,y=zip(*points);xm=statistics.mean(x);ym=statistics.mean(y)
    a=sum((xx-xm)*(yy-ym) for xx,yy in points)/sum((xx-xm)**2 for xx in x)
    b=ym-a*xm
    return dict(slope=a,intercept=b,max_abs_residual=max(abs(yy-a*xx-b) for xx,yy in points),points=points)

def main():
    static=audit();smoke=json.loads((H/'smoke_v1/result.json').read_text());matrix=json.loads((H/'matrix_v1/result.json').read_text())
    assert smoke['status']==matrix['status']=='PASS' and smoke['eligible'] and matrix['eligible']
    assert smoke['binary_sha256']==matrix['binary_sha256']==sha(H/'mma_supply')
    assert len(smoke['rows'])==96 and len(matrix['rows'])==192
    groups=defaultdict(list)
    for r in matrix['rows']:
        assert r['output_exact'] and r['unique_sms']==r['grid'] and r['warmup']==10
        groups[r['ts'],r['grid'],r['smem'],r['batch'],r['iterations']].append(r)
    points=[]
    for (ts,grid,smem,batch,it),rows in sorted(groups.items()):
        assert len(rows)==2
        # For grid148, each launch is represented by its slowest timed CTA.
        chosen=min(rows,key=lambda r:max(r['cycles']))
        points.append(dict(ts=ts,grid=grid,smem=smem,batch=batch,iterations=it,selected_sample=chosen['sample'],
            best_max_CTA_cycles=max(chosen['cycles']),best_max_CTA_cycles_per_iteration=max(chosen['cycles'])/it,
            all_sample_max_CTA_cycles=[max(x['cycles']) for x in rows],
            minimum_any_CTA_cycles=min(min(x['cycles']) for x in rows),
            selected_CTA_min=min(chosen['cycles']),selected_CTA_median=statistics.median(chosen['cycles'])))
    curves=[]
    for ts in (0,1):
        for grid in (1,148):
            for smem in (32896,190464):
                batchfits=[]
                for b in (1,4,16,64):
                    selected=[r for r in points if (r['ts'],r['grid'],r['smem'],r['batch'])==(ts,grid,smem,b)]
                    f=fit([(r['iterations'],r['best_max_CTA_cycles']) for r in selected])
                    batchfits.append(dict(batch=b,iterations_fit=f))
                f=fit([(x['batch'],x['iterations_fit']['slope']) for x in batchfits if x['batch']>=4])
                curves.append(dict(ts=ts,grid=grid,smem=smem,batch_fits=batchfits,batch4_16_64_fit=f))
    counters=[]
    funcs=parse_sections((H/'sass.txt').read_text())
    for ts,arm in enumerate(('ss','ts')):
        d=H/f'counter_{arm}_v1';r=json.loads((d/'result.json').read_text());v,u=read_raw_csv(d/'capture.csv')
        n=lambda k:float(v[k].replace(',',''))
        assert n('sm__ops_path_tensor_op_utcqmma_src_fp8_dst_fp32_sparsity_off.sum')==2*128**3*32*16*148
        assert n('sm__inst_executed_pipe_tensor.sum')==4*32*16*148
        assert n('profiler__replayer_passes')==1
        for k,want in [('launch__grid_size',148),('launch__block_size',512),('launch__shared_mem_per_block_static',0),('launch__shared_mem_per_block_dynamic',190464),('launch__shared_mem_per_block_driver',1024)]:assert n(k)==want
        name=next(k for k in funcs if f'ILb{ts}E' in k);words=encode(funcs[name]);rep=d/'profile/capture.ncu-rep'
        assert rep.read_bytes().count(words)==1
        counters.append(dict(arm=arm,result_sha256=sha(d/'result.json'),report_sha256=sha(rep),csv_sha256=sha(d/'capture.csv'),
             function=name,full_function_bytes_match=True,function_sha256=hashlib.sha256(words).hexdigest(),metrics=v,units=u,
             original_eligible=r['eligible'],observation=r['observation'],
             role='Dynamic work/identity validation only. Short process duration leaves activity unknown; no timing claim is drawn from this capture.'))
    out=dict(status='PASS_SINGLE_CTA_MMA_SERVICE',binary_sha256=sha(H/'mma_supply'),static_audit_sha256=sha(H/'static_audit.json'),
        smoke_sha256=sha(H/'smoke_v1/result.json'),matrix_sha256=sha(H/'matrix_v1/result.json'),points=points,curves=curves,counters=counters,
        timing='clock64 in MMA issuing thread, includes inner issue loops and final completion, excludes initialization/output checks/host/launch. Grid148 uses min over two launches of each launch maximum CTA interval.',
        caveats=['Internal repeated tile, not end-to-end attention or GEMM.', 'Inputs and scale pre-resident; no TMA or scale copy inside timed interval.',
                 'All MMA contributes to exact output. Every sample/CTA retained.', 'No clock or power changes. Sampled idle observation cannot prove exclusivity.',
                 '256 cycles/group is measured service slope. Fit intercept includes issue/commit/wait and is not a pure instruction latency.',
                 'Do not interpret NCU whole-kernel tensor active as inner timed-loop utilization. Initialization and output are outside clock64 but inside kernel.'])
    (H/'SUMMARY.json').write_text(json.dumps(out,indent=2)+'\n')
    lines=['# 单 CTA MXFP8 MMA 供给基准','',
      '本轮匹配 LP-FA4 每个 QK/PV 的 M128×N128×K128、cta_group::1。SS 使用 SMEM A/B，TS 使用 TMEM A、SMEM B；每组保留四条 K32 MMA。这里不是两个完整 FA shape 的新时延，FA 双 shape 结果保留在总报告。','',
      '预热10次，正式2次。设备 clock64 只覆盖提交循环及最后完成等待；初始化、校验、CPU循环和启动不在计时区间。grid148每次使用148个不同SM；主结果先取每个launch最慢CTA的内部周期，再取两个launch的最小值。所有CTA和所有样本保留，不用最快单CTA代替整卡。','',
      '| 路径 | Grid | 动态SMEM B | 连续组服务斜率 cycles/K128 | 每批固定项 cycles | batch拟合最大残差 cycles |','|---|---:|---:|---:|---:|---:|']
    for c in curves:
        f=c['batch4_16_64_fit'];lines.append(f"| {'TS' if c['ts'] else 'SS'} | {c['grid']} | {c['smem']} | {f['slope']:.3f} | {f['intercept']:.3f} | {f['max_abs_residual']:.3f} |")
    lines+=['','先对8/32/128个iteration拟合周期斜率，再对batch4/16/64拟合每批斜率；batch1单独保留，不强行纳入大批量模型。固定项混合提交、循环、commit与等待，不能命名为纯mbarrier指令延迟。','',
      '96条smoke正式记录（48配置）和192条矩阵正式记录（96配置）全部输出精确相等。smoke覆盖非均匀行/列/K分组输入、三个pattern与两种scale，所有warmup也校验。反汇编确认计时区间4条MMA、1条commit和完成等待，无GMEM/SMEM显式load-store、无UTCCP/TMA/softmax；矩阵操作的异步SMEM读取当然仍保留。SS/TS寄存器54/50，无local spill。','',
      'cuobjdump显示SHARED1024，NCU实际launch进一步区分为static0、driver1024、dynamic190464；因此1024B是driver保留，不是额外用户静态数组。两条NCU报告中完整函数机器码均与编译结果一致，MMA指令数均为303104、FP8 ops均为317827579904，精确匹配4×32×16×148及2×128³×32×16×148。','',
      '两次NCU进程小于监控所需的2秒，原eligible=false和UNKNOWN保留；只用其验证实际指令与工作量，不能拿它们的时延作清洁性能数据。正式矩阵与smoke的原监控均通过。','',
      '解释：两种输入路径的大批量服务斜率都约256 cycles/K128；LP每个双Q/KV步有四组，约1024 cycles计算预算，与实际TC活跃周期一致。资源占用增到LP相同190464B并未显著改变本基准斜率。该结果说明预驻留操作数下SMEM/TMEM输入可支持这一级MMA服务能力，但没有排除完整流水中的端口竞争、SF复制、TMA供给及生产者等待。','',
      '当前仅测完预驻留MMA。下一阶段独立加入与LP匹配的scale复制，再加入TMA；不能提前把剩余全部归因于SMEM或HBM。']
    (H/'RESULTS.md').write_text('\n'.join(lines)+'\n')
    print(json.dumps(dict(status=out['status'],curves=curves,counters=[dict(arm=x['arm'],full_function_bytes_match=x['full_function_bytes_match'],eligible=x['original_eligible']) for x in counters]),indent=2))

if __name__=='__main__':main()
