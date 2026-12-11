"""Validate unchanged captured code and memory models, retaining rejected batches."""
import hashlib
import json
from pathlib import Path
import sys
import tarfile

H=Path(__file__).resolve().parent;P=H.parent
sys.path.insert(0,str(P))
from extract_lp_ncu_cubin import extract
from prepare_recompiled_corr_policy import parse_sections,encode
from prepare_ordinary_counter_run import read_raw_csv

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def num(x):return float(x.replace(',',''))
def integer(x):return int(x.replace(',',''))
def save(p,x):p.write_text(json.dumps(x,indent=2)+'\n')

def main():
    review=json.loads((H/'postcapture_review.json').read_text())
    assert review['status']=='PASS_POST_GPU_COMPLETION_OBSERVATION_REVIEW' and review['reviewed_eligible']
    assert sha(H/review['directory']/'result.json')==review['result_sha256']
    assert sha(H/review['directory']/'worker/run.json')==review['worker_sha256']
    assert sha(H/review['directory']/'profile/telemetry.jsonl')==review['telemetry_sha256']
    rows=[]
    for f in sorted(H.glob('*/result.json')):
        r=json.loads(f.read_text());assert r['status']=='PASS_CONSTANTP_MEMORY_CAPTURE'
        w=f.parent/'worker';worker=json.loads((w/'run.json').read_text())
        assert sha(w/'run.json')==r['worker_json_sha256']
        assert worker['compiled_cubin_sha256']==worker['selected_cubin_sha256']==r['selected_cubin_sha256']=='e3a855c31af095b9e9e23e448b8dbce6e166392ea2c9fe35e29eb22b3650a1e2'
        assert worker['post_capture_same'] and worker['finite'] and worker['control_bitwise_equal']
        raw,_=extract((w/'selected.o').read_bytes());assert raw==(w/'selected.cubin').read_bytes()
        assert hashlib.sha256(raw).hexdigest()==r['selected_cubin_sha256']
        words=encode(parse_sections((w/'selected.sass').read_text())[worker['function']])
        assert hashlib.sha256(words).hexdigest()==r['function_sha256']
        report=Path(r['ncu_report']);assert sha(report)==r['report_sha256'] and report.read_bytes().count(words)==1
        assert r['actual_full_function_bytes_match'] and r['selected_source_matches']
        values,units=read_raw_csv(f.parent/'capture.csv')
        assert all(values[k]==v and units[k]==r['units'][k] for k,v in r['metrics'].items())
        rows.append(dict(directory=f.parent.name,path=str(f),sha256=sha(f),result=r))
    selected=[]
    for s in (170100,510300):
        c=40*((s+255)//256);n=(s+127)//128;w=c*n
        for group in ('traffic','smem'):
            candidates=[x for x in rows if x['result']['shape'][2]==s and x['result']['memory_group']==group and (x['result']['eligible'] or x['directory']==review['directory'])]
            assert candidates,(s,group,'No eligible memory capture')
            x=candidates[-1];r=x['result'];m=r['metrics'];units=r['units']
            assert r['observation']['configured_clock_power']==['2032, 3996, 1100.00']
            dt=num(m['gpu__time_duration.sum'])*{'ns':1e-9,'us':1e-6,'second':1}[units['gpu__time_duration.sum']]
            result=dict(sequence=s,group=group,directory=x['directory'],original_eligible=r['eligible'],postcapture_review_used=x['directory']==review['directory'],C=c,N=n,W=w,duration_ms=dt*1000,
                normalized_elapsed_cycles=num(m['sm__cycles_elapsed.avg'])*148/w,MHz=num(m['sm__cycles_elapsed.avg'])/dt/1e6)
            if group=='traffic':
                tma_read=integer(m['l1tex__m_xbar2l1tex_read_bytes_mem_global_op_tma_ld.sum'])
                tma_write=integer(m['l1tex__m_l1tex2xbar_write_bytes_mem_global_op_tma_st.sum'])
                payload=c*256*128+c*2*n*128*128
                assert tma_read==payload+payload//32
                assert tma_write==2*(40*s*128*2)
                dram=integer(m['dram__bytes.sum']);l2=integer(m['lts__t_bytes.sum'])
                result.update(TMA_read_bytes=tma_read,TMA_store_raw_bytes=tma_write,DRAM_bytes=dram,DRAM_GB_per_s=dram/dt/1e9,
                    L2_bytes=l2,L2_hit_percent=num(m['lts__t_sector_hit_rate.pct']),L2_TB_per_s=l2/dt/1e12,
                    TMA_executed=integer(m['sm__inst_executed_pipe_tma_pred_on_any.sum']),TMA_requests=integer(m['l1tex__tmain_requests.sum']))
                assert result['TMA_executed']==result['TMA_requests']
            else:
                keys=dict(lsu_read='l1tex__data_pipe_lsu_wavefronts_mem_shared_cmd_read.sum',lsu_write='l1tex__data_pipe_lsu_wavefronts_mem_shared_cmd_write.sum',utccp='l1tex__data_pipe_tc_wavefronts_mem_shared_op_utccp.sum',mma_a='l1tex__data_pipe_tc_wavefronts_mem_shared_op_utcmma_matrix_a.sum',mma_b_1cta='l1tex__data_pipe_tc_wavefronts_mem_shared_op_utcmma_matrix_b_scope_1cta.sum')
                counts={k:integer(m[v]) for k,v in keys.items()}
                assert counts['utccp']==32*w and counts['mma_a']==256*w and counts['mma_b_1cta']==512*w
                result.update(raw_wavefronts=counts,wavefronts_per_step={k:v/w for k,v in counts.items()},logical_MMA_SF_read_B_per_step=102400,
                    model_128B_per_cycle_assumed_read_cycles=800,model_TMA_fill_B_per_step=33792,model_TMA_fill_128B_units=264,
                    warning='128B/cycle is a previously stated modeling assumption, not a measured B300 read/write peak. Do not add read/fill cycles without port and overlap evidence.')
            selected.append(result)
    summary=dict(status='PASS_CONSTANTP_MEMORY_EVIDENCE',rows=rows,selected=selected,postcapture_review=review,
        caveats=['Current code is constant-P/local-scale/Oskip, not correct FA.','All selected captures use the exact same complete control cubin as the two-shape performance/counter experiment.',
                 'NCU replay duration is diagnostic; not an additional clean performance sample.','Rejected batches and original labels remain.','TMEM, SMEM, L2, DRAM units differ; average traffic is not a critical-path attribution.',
                 'Raw TMA stores remain 2x logical BF16 O size, as in earlier captures. This discrepancy is not resolved and does not prove duplicate output writes.'])
    save(H/'SUMMARY.json',summary)
    lines=['# constant-P / local-scale / Oskip：实际内存流量','',
        '两个shape均为(1,40,S,128)。主核与内部等待实验的control完全相同，完整cubin SHA256为e3a855c31af095b9e9e23e448b8dbce6e166392ea2c9fe35e29eb22b3650a1e2。这里没有新的kernel修改，没有插入时间戳。所有臂仍是故意改变FA数学的诊断。','',
        '每次10次预热、worker发射2次正式调用，NCU选1次主kernel；traffic 3 passes、smem 4 passes。以下速率只除以同一次NCU设备时长，不拿NSYS最优时延代替分母。','',
        '## HBM、L2和TMA','',
        '| S | NCU诊断ms | HBM合计GB | HBM平均GB/s | L2合计TB | L2命中率 | TMA读取TB |','|---:|---:|---:|---:|---:|---:|---:|']
    for r in selected:
        if r['group']=='traffic':lines.append(f"| {r['sequence']} | {r['duration_ms']:.6f} | {r['DRAM_bytes']/1e9:.6f} | {r['DRAM_GB_per_s']:.3f} | {r['L2_bytes']/1e12:.6f} | {r['L2_hit_percent']:.2f}% | {r['TMA_read_bytes']/1e12:.6f} |")
    lines+=['','两shape的TMA输入读取都精确匹配Q/K/V payload加每32个数据一个scale的模型：`payload=C×256×128+C×2×N×128×128`，`TMA read=payload×33/32`。TMA指令/请求和历史原生、oneadd对应值相同。修改softmax数据路径没有删掉输入TMA工作，但HBM实际流量和L2命中仍可能随调度与缓存状态变化。','',
        'TMA raw store仍为3483648000/10450944000 B，等于逻辑BF16 O的2倍。该计数差异尚未解释，保留原值，不把它重新定义成逻辑输出或认定重复写O。','',
        '## 经过SMEM的工作','',
        '| S | LSU read wavefront | LSU write wavefront | UTCCP | MMA A | MMA B 1CTA | elapsed cycles/逻辑步 |','|---:|---:|---:|---:|---:|---:|---:|']
    for r in selected:
        if r['group']=='smem':
            w=r['raw_wavefronts'];lines.append(f"| {r['sequence']} | {w['lsu_read']} | {w['lsu_write']} | {w['utccp']} | {w['mma_a']} | {w['mma_b_1cta']} | {r['normalized_elapsed_cycles']:.3f} |")
    lines+=['','两shape每逻辑双Q/KV步均为UTCCP 32、MMA A 256、MMA B 512个raw wavefront，与之前未删softmax的对应工作量相同。独立布局模型给出每步SMEM读取：Q作A 32768 B、K/V作B 65536 B、scale 4096 B，共102400 B；KV与scale的TMA填充为33792 B/步，另有Q一次性填充和epilogue/LSU摊销。','',
        '沿用此前明确标注的128 B/cycle模型假设，读侧等效800 cycles，TMA填充为264个128B份额。它不是本机B300独立测得的读写峰值；读写端口是否共享、是否与MMA重叠尚无此轮实证，不能直接把800+264当成实际SMEM耗时，更不能把wavefront计数当作逐段互斥cycles。','',
        '本轮作用是补齐constant-P版本自身的内存证据：MMA/scale所需SMEM工作和TMA输入工作确实保留。它还不足以单独断定SMEM、TMEM或HBM中的哪一个造成剩余约三分之一非TC时间。此前跳过内部stats-empty没有周期收益；下一层候选是具有源码完成链依据的score-drain通知消融，见NEXT_SCORE_DRAIN_DESIGN.md，仅为设计。','',
        '## 采集与排除记录','', '| 批次 | eligible | 原始监测标签 |','|---|---|---|']
    for x in rows:
        r=x['result'];lines.append(f"| {x['directory']} | {r['eligible']} | {', '.join(r['observation']['labels'])} |")
    lines+=['','最初no-resident启动策略等待120秒未找到空档，未发射GPU worker，失败记录保留。之后采用已有pmon采样机制：连续两个全局利用率为0且没有外部active/unknown的样本后才启动；允许已确认空闲的常驻进程。全过程没有暂停外部任务、修改clock/power或获取其他实验锁。','',
        '采样无法证明绝对独占。短SMEM首批观察到tensor_freq活动，另一些批次遇到无表头的pmon空行。采用的短SMEM为gap3：原eligible=false和UNKNOWN不变，补充审查证明唯一缺表头查询开始于最终CAPTURE_COMPLETE结果记录之后至少1.678秒，晚于保守完成上界再加1秒padding；采集前至全部GPU工作完成的监测无外部活动。采用状态与原标签分列保存，见postcapture_review.json。其余被排除批次仍保留。只补测受影响的组，未修改原标签。SUMMARY.json记录具体批次、原始计数、单位和哈希。']
    (H/'RESULTS.md').write_text('\n'.join(lines)+'\n')
    files=[]
    for f in sorted(H.rglob('*')):
        if not f.is_file() or '__pycache__' in f.parts or f.name=='evidence_manifest.json':continue
        files.append(dict(path=f.relative_to(H).as_posix(),bytes=f.stat().st_size,sha256=sha(f)))
    save(H/'evidence_manifest.json',dict(files=files,summary_sha256=sha(H/'SUMMARY.json'),report_sha256=sha(H/'RESULTS.md')))
    archive=P/'lp_constantp_memory_evidence_v1.tar.gz';assert not archive.exists()
    with tarfile.open(archive,'w:gz') as t:
        for f in files:t.add(H/f['path'],arcname=f['path'],recursive=False)
        t.add(H/'evidence_manifest.json',arcname='evidence_manifest.json')
    print(json.dumps(dict(status=summary['status'],selected=selected,archive=str(archive),bytes=archive.stat().st_size,sha256=sha(archive),files=len(files)),indent=2))

if __name__=='__main__':main()
