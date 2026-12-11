"""Write the measured-results document only after complete reviewed capture set."""
import json
from run_worker import HERE,ARMS,sha

def main():
    s=json.loads((HERE/'SUMMARY.json').read_text());assert s['status']=='PASS_BOTH_SHAPES_ALL_FOUR_PARENTS_MATCHED_PROBE_EVIDENCE'
    groups={(g['sequence'],g['arm']):g for g in s['groups']}
    names={'native_control':'完整FA/原等待','native_defer_qk0_wait':'完整FA/等待后移','diagnostic_control':'constant-P诊断/原等待','diagnostic_defer_qk0_wait':'constant-P诊断/等待后移'}
    text=['# LP-FA4：匹配MMA角色的等待转移实测','',
          '两个目标shape均已完成：4个母本 × off/on/on/off，共32批正式捕获。结果说明原位置等待消失后，其他就绪等待或循环另一侧的跨度会增加；不能把被移走的等待直接视为完整FA的可获收益。constant-P是改变数学的诊断版本。','',
          '## 主kernel时延与探针扰动','',
          '每批10次预热、2次正式调用，仅统计NSYS主kernel的设备时长；初始化、量化、编译、host循环、启动等待均不计入。每个off/on各有两批、四个样本。下表最优值只针对本次匹配采样批次，不能当作历史所有实验的最优值。','',
          '| S | 母本 | off最优ms | on最优ms | 探针时延变化 |','|---:|---|---:|---:|---:|']
    for q in (170100,510300):
        for a in ARMS:
            g=groups[(q,a)];text.append(f'| {q} | {names[a]} | {g["off_best_ms"]:.6f} | {g["on_best_ms"]:.6f} | {g["min_latency_probe_change_percent"]:+.3f}% |')
    text+=['','两个on批次都保留最终一次launch的探针buffer。该buffer不一定属于上表最优时延的那次launch；SUMMARY.json逐批保存对应的第二次时延。两批/四次样本不能提供稳定均值或统计显著性结论。','',
           '## 六个区间的实际含义','',
           '| 区间 | 测到的程序跨度 |','|---|---|',
           '| A→B | 原位置QK0完成等待及少量控制 |',
           '| B→C | P1/O1就绪等待 |',
           '| C→D | PV1准备、提交及处理版后移的QK0等待 |',
           '| D→E | p0 named通知等待和准备 |',
           '| E→F | QK1准备、提交、完成等待 |',
           '| F→下个A | 循环另一侧的PV0/QK0及其等待 |','',
           '只采CTA0首个m0/head0/batch0 work tile、warp12 lane0（tid384）。early为新QK步骤j=8..15，late为j=N−16..N−9；同轮PV消费j−1。每个窗口8个采样步形成7个完整A→下个A区间，汇总两次on捕获的14个局部步。下表使用算术平均，六项之和严格等于平均完整步长；不把各项中位数相加。','',
           '| S | 窗口 | 母本 | A→B ns | B→C ns | C→D ns | D→E ns | E→F ns | F→下A ns | 整步ns |',
           '|---:|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for q in (170100,510300):
        for w in ('early','late'):
            for a in ARMS:
                g=groups[(q,a)]['mean_windows'][w];vals=' | '.join(f'{v:.1f}' for v in g['mean_spans_ns'])
                text.append(f'| {q} | {w} | {names[a]} | {vals} | {g["mean_full_step_ns"]:.1f} |')
    text+=['','## 完整FA中等待去了哪里','']
    for q in (170100,510300):
        c,t=groups[(q,'native_control')],groups[(q,'native_defer_qk0_wait')]
        for w in ('early','late'):
            cv,tv=c['mean_windows'][w],t['mean_windows'][w];x,y=cv['mean_spans_ns'],tv['mean_spans_ns']
            text.append(f'- S={q}、{w}：A→B {x[0]:.1f}→{y[0]:.1f}ns；P1/O1等待 {x[1]:.1f}→{y[1]:.1f}ns；F→下A {x[5]:.1f}→{y[5]:.1f}ns；整步 {cv["mean_full_step_ns"]:.1f}→{tv["mean_full_step_ns"]:.1f}ns。')
    text+=['',
           '完整FA的early窗口中，原QK0等待缩短伴随P1/O1等待增加；长shape的late窗口也体现相同转移。短shape的late窗口则主要在循环另一侧增加跨度。因此当前证据支持等待之间的覆盖与迁移，不能唯一归咎于一个等待点。B→C是P发布与O校正的联合就绪条件，本探针没有进一步区分这两项。','',
           '这些是独立launch的局部程序时间，受当前调度、数据和频率影响；不等于全grid周期占比，不表示某组件被隐藏的精确百分比。整体探针开销小，不能保证被采样的局部步骤也只有同样小的扰动：timer、存储及控制流可能改变局部竞争。各母本采用相同六个采样边界，结果用于等待转移的方向性证据，不把跨度当作纯wait延迟。globaltimer存在采样粒度限制，某个短区间显示0ns不代表该路径没有指令。','',
           '此前普通NCU已表明同一等待后移在constant-P诊断中减少约12.4% elapsed cycles，而完整FA未受益。本轮时间戳解释了为什么不能把诊断版收益直接迁移到完整FA。MMA提交是异步的：图中提交区间短，不能据此判断Tensor Core仅执行了很短时间；TC活动预算应以普通counter为准。','',
           '## 输出、机器码与活动窗口核验','',
           '- 四个母本分别在H40长度127/8065/8193进行off/on对照，每个worker连续20次输出逐位一致且有限。完整FA另外与原BF16输入的分块FP32参考比较，沿用原LP-FA4质量门；诊断版本不冒充正确FA。',
           '- 两个大shape的每个on捕获都重新编译，并在同输入上与off逐位比较；每个off完整函数机器码与各自原母本相同。没有拿8193的探针机器码替代大shape。',
           '- 开启探针后48条MMA、score/P数据指令、同步、exp/row_sum等受保护操作数量保持；额外有6条globaltimer读取与对应存储，以及索引/控制开销。多出的两条MUFU.RCP已核对属于整数索引的I2F→RCP→F2I链；并非softmax增加两次浮点倒数。',
           '- 所有实际大shape导出均为REG128、STACK0、LOCAL0，无LDL/STL；寄存器分配与整数排程仍有变化，MOV.SPILL/R2UR.FILL等实际差异逐一保存在binary_audit.json。不能声称除了六条timer之外二进制完全不变。',
           '- 反汇编逐个核对A/B/C/D/E/F：A→B或C→D中的QK0等待、B→C的P1/O1等待、C→D四条PV1 MMA、D→E的p0通知，以及E→F四条QK1 MMA和完成等待均匹配设计。',
           '- 每次都在观测到空闲后启动，全过程记录pmon和compute-app快照。仅缺空行表头的情况，按同run严格相同空行补充审查；原标签及原telemetry不改，未接纳实际foreign activity。没有改clock/power或控制其他任务，采样仍不能证明绝对独占。','',
           '## 全部设备时延样本','',
           '| S | 母本 | off四次ms | on四次ms |','|---:|---|---|---|']
    for q in (170100,510300):
        for a in ARMS:
            g=groups[(q,a)];off=', '.join(f'{v:.6f}' for v in g['off_samples_ms']);on=', '.join(f'{v:.6f}' for v in g['on_samples_ms'])
            text.append(f'| {q} | {names[a]} | {off} | {on} |')
    text+=['','## 实测图','',
           '[双shape分段汇总](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_mma_probe_cpu_v3/figures/wait_transfer_measured.png)、[170100实测程序时间线](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_mma_probe_cpu_v3/figures/mma_timeline_170100.png)、[510300实测程序时间线](C:/F/Project/BenchMark/B300/FA/component_ablation_20261201/lp_mma_probe_cpu_v3/figures/mma_timeline_510300.png)。各图另存SVG。时间线每行来自不同launch并各自从A=0开始，不能当成多个warp同时发生的重叠图。','',
           '## 下一步','',
           '不再仅围绕某个等待点反复删除。下一项独立实验应匹配LP-FA4的1CTA、M128/N128/K128与MXFP8 scale布局，测SS/TS真实服务曲线，再逐步加入SF复制和TMA输入。旧2SM微基准不能直接代替这个上限。F→下A仍是联合跨度，如后续需要，应以独立匹配探针拆分，不能现在就宣布它是SMEM或HBM瓶颈。','',
           f'SUMMARY.json SHA256：`{sha(HERE/"SUMMARY.json")}`。原始逐launch时间戳、机器码、监控和全部样本随证据包保留；32份NSYS原报告留远端并保存SHA。']
    (HERE/'RESULTS.md').write_text('\n'.join(text)+'\n',encoding='utf-8')
    print('WROTE',HERE/'RESULTS.md')

if __name__=='__main__':main()
