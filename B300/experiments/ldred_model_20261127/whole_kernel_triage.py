"""Whole-kernel triage from existing evidence; no FA-derived model parameters."""
from pathlib import Path
from collections import Counter
import csv,hashlib,json,math,re
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
with (p/'ncu_model_q170100_raw.csv').open(encoding='utf-8-sig',newline='') as f:
    units,raw=list(csv.DictReader(f))
with (p/'ncu_model_q170100_details.csv').open(encoding='utf-8-sig',newline='') as f:
    details=list(csv.DictReader(f))
def detail(name):
    rs=[r for r in details if r.get('Metric Name')==name];assert len(rs)==1
    return float(rs[0]['Metric Value'])
with (p/'ncu_model_source.csv').open(encoding='utf-8-sig',newline='') as f:
    next(f);stalls=list(csv.DictReader(f))
with (p/'ncu_model_instruction_source.csv').open(encoding='utf-8-sig',newline='') as f:
    next(f);instructions=list(csv.DictReader(f))
base=int(stalls[0]['Address'],16)
total=sum(int(r['stall_long_sb']) for r in stalls)
top=[dict(pc=hex(int(r['Address'],16)-base),instruction=r['Source'].strip(),samples=int(r['stall_long_sb']),
          fraction_of_long_sb_samples=int(r['stall_long_sb'])/total)
     for r in sorted(stalls,key=lambda r:int(r['stall_long_sb']),reverse=True)[:20]]
local=[]
for r in instructions:
    if re.search(r'\b(LDL|STL)(\.|\s)',r['Source']) and int(r['Instructions Executed'])>0:
        local.append(dict(pc=hex(int(r['Address'],16)-base),instruction=r['Source'].strip(),
                          warp_instructions=int(r['Instructions Executed']),samples=int(r['# Samples'])))
local_sum=sum(r['warp_instructions'] for r in local)
assert local_sum==int(detail('Local Memory Spilling Requests'))==70777280
hot=[r for r in local if int(r['pc'],16)>=0xe340]
assert len(hot)==10 and {r['warp_instructions'] for r in hot}=={7064960}
assert sum('LDL' in r['instruction'] for r in hot)==8 and sum('STL' in r['instruction'] for r in hot)==2
geometry=[]
for h,s in [(16,4096),(16,8192),(16,16384),(16,170100),(16,510300),(40,170100),(40,510300)]:
    clusters=math.ceil(s/256)*h;waves=math.ceil(clusters/74)
    geometry.append(dict(h=h,s=s,clusters=clusters,concurrent_cluster_capacity=74,waves=waves,
                         ideal_uniform_wave_efficiency=clusters/(74*waves)))
maxsm=float(raw['sm__cycles_active.max']);minsm=float(raw['sm__cycles_active.min'])
result=dict(status='Whole-kernel evidence inventory and new hypotheses; not a fitted latency model',
    historical_profile=dict(shape=[1,16,170100,128],clock_control='base',sm_frequency_hz=detail('SM Frequency'),
        dram_throughput_pct=detail('DRAM Throughput'),l2_hit_pct=detail('L2 Hit Rate'),
        issue_active_per_active_cycle=float(raw['smsp__issue_active.avg.per_cycle_active']),
        tensor_active_pct_of_elapsed=float(raw['sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed']),
        blocks_per_SM_limit_registers=int(raw['launch__occupancy_limit_registers']),
        blocks_per_SM_limit_shared=int(raw['launch__occupancy_limit_shared_mem']),threads_per_block=int(raw['launch__block_size']),
        resident_warp_ceiling_from_CTA_resources=16,
        active_SM_cycle_min_max_fractional_spread=(maxsm-minsm)/maxsm),
    static_uniform_work_geometry=geometry,geometry_assumptions='One equal-duration work item per2SMcluster,74resident clusters; not an actual scheduling or time measurement.',
    local_memory_instructions=local,local_request_total=local_sum,
    loader_hot_loop_local_instructions_per_four_KV=dict(loads=8,stores=2),
    local_memory_interpretation='Descriptor/carry spills in load warp are a falsifiable candidate; request count is not overhead time.',
    long_sb_samples=total,top_long_sb_samples=top,
    epilogue_wait=dict(pc='0x132c0',barrier_offset='0x2bd50',producer_arrive_pc='0x96e0',resume_pc='0x10770',
        interpretation='Idle epilogue waits for correction completion; large consumer sampling is not evidence of a causal epilogue bottleneck.'),
    followup=['Measure active vs eligible warps with hardware-only whole-kernel counters across shapes and head counts.',
              'Audit exact compiled register budgets and build provenance before a loader-register/spill A/B.',
              'Track producer progress and cross-role availability; do not identify the critical path solely by high consumer stall samples.',
              'Check memory-path latency and cache/TMA demand independently; low DRAM bandwidth does not exclude them.'],
    full_FA_timing_used_for_theory=False,new_hardware_parameters=False,new_hardware_collection='Failed preparing first kernel; zero valid new reports; no automatic retry',
    source_sha256={n:sha((p/n).read_bytes()) for n in ['ncu_model_q170100_raw.csv','ncu_model_q170100_details.csv',
        'ncu_model_source.csv','ncu_model_instruction_source.csv','ldred32.sass','whole_kernel_triage.py','whole_kernel_build_provenance.json']})
(p/'whole_kernel_triage.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
rows='\n'.join(f"|{r['h']}|{r['s']}|{r['clusters']}|{r['waves']}|{100*r['ideal_uniform_wave_efficiency']:.4f}%|" for r in geometry)
doc=f'''# 从整个FA kernel寻找瓶颈

按用户最新要求，后续不局限于一段循环或单条同步指令，转向全kernel的资源、并行度、任务分布和阶段供给关系。现有ready校准只作为已完成的一项参数证据。

## 全kernel已有证据

以下来自历史H16/S170100整核NCU记录，约1081.77MHz基础频率；不是本次新性能测量，也不用于拟合理论延迟。

|观测|数值|含义与边界|
|---|---:|---|
|DRAM吞吐/峰值|0.12%|本记录不支持HBM带宽饱和；仍可能有缓存/TMA延迟|
|L2命中率|99.49%|存在大量片上复用|
|SMSP发射活跃/active cycle|约0.50|约一半活跃周期有发射，仍需测eligible warp供给|
|Tensor Core活跃/elapsed cycle|39.93%|是计数器口径，不直接等于有效FP8 FLOPS利用率|
|资源允许的CTA/SM|1|寄存器和shared各自限制到1个，512线程，即最多16个resident warp|
|SM active cycles极差/最大值|{100*(maxsm-minsm)/maxsm:.3f}%|该记录没有显示巨大的SM粗粒度不均衡；瞬时/阶段差异仍需检查|

## 全局工作量与尾波

按2SMcluster处理256个query行、74个cluster并发、所有cluster工作等长计算。该独立几何模型没有使用FA运行时间：

|H|S|cluster任务数|波数|理想均匀波次效率|
|---:|---:|---:|---:|---:|
{rows}

长序列的最后一波空槽比例很小，单靠这种尾波粒度不能解释很大的差距。实际任务长短、SM覆盖与同步不均衡需要另测，不能把理想几何效率等同于实测利用率。

## 候选：搬运warp的寄存器与局部内存路径

原生机器码的搬运主体每4个KV tile有8条LDL和2条STL。历史整核记录中每条执行7,064,960次，另有6条初始化STL各21,280次；总和恰好等于NCU的70,777,280次Local Memory Spilling Requests。

这些访问的时间占比尚未确定，不能由请求数量直接换算损失。值得先核对实际编译的寄存器预算与build来源，再设计只改变搬运warp寄存器预算的消融。已核对实际使用的fmha_mxfp8_n128_schedule.hpp及flags.make：MXFP8_WS_REGSM开启，softmax184，Other默认32，与SASS一致。Load角色在sm100_fmha_fwd_kernel_mxfp8_pvmx.hpp:1009使用该预算；同一个Other宏也用于MMA和Epilogue。因此若做搬运预算消融，应仅改变Load分支，不能把修改Other宏的结果全部归因于搬运。

## 等待样本不等于根因

long-scoreboard样本中0x7c90占45.78%、0x9b90占20.16%，分别落在correction/softmax消费者等待处。0x132c0占13.56%，实际是epilogue等待0x2bd50 barrier；correction在0x96e0发到达后，epilogue才继续0x10770。收尾warp等待其他工作期间的高采样，不证明收尾本身在限制速度。

需要结合生产者的供给、可发射warp数和执行单元活跃度来判定关键路径。`run_whole_kernel_diagnostics.py`已准备H16/S8192、H16/S170100、H40/S170100的前后顺序采集，每配置10次预热，使用普通硬件指标，未请求SourceCounters或globaltimer。等待空闲后，首次H16/S8192采集在NCU准备kernel时报Unknown Error/application9，0份有效新报告，进程已退出。失败原因未确定，不把它视为FA精度错误，不自动重试。失败日志与原始记录已归档；下一步准备仅改变Load分支寄存器预算的精度/时延对照。

理论模型不会使用这些完整FA时延拟合参数；整核计数器用于选假设和检查现象。
'''
(p/'WHOLE_KERNEL_TRIAGE.md').write_text(doc,encoding='utf-8',newline='\n')
print('WHOLE_KERNEL_TRIAGE_WRITTEN',local_sum,'requests; model parameters unchanged')
