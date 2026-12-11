# LP-FA4：score-drain通知消融

两个目标shape均为(1,40,S,128)。母本是constant-P + 本地scale=1 + O全跳过，原stats-empty等待完整保留；处理版只配对省去无score reader的稳态named通知。两臂都是数学诊断，不是正确FA。

## 主kernel时延

10次预热、2次正式调用，取NSYS设备主kernel时长最小值；设置、host循环、等待及启动间隙不计入。

| Shape | 保留通知 ms | 跳过通知 ms | 最小时延减少 |
|---|---:|---:|---:|
| (1,40,170100,128) | 206.978320 | 205.848747 | 0.546% |
| (1,40,510300,128) | 2157.556668 | 2070.800402 | 4.021% |

全部样本和原监测状态：

| 批次 | 两次 ms | 原eligible | 补充审查后采用 |
|---|---|---|---|
| perf_control_170100_v1 | 206.978320, 216.007497 | False | True |
| perf_control_510300_v1 | 2181.550260, 2157.556668 | False | True |
| perf_skip_steady_drain_170100_v1 | 205.848747, 213.741696 | False | True |
| perf_skip_steady_drain_510300_v1 | 2070.800402, 2075.862896 | True | True |

## 周期与真实工作量

| S | 周期减少 | elapsed cycles/逻辑步 前→后 | TC active 前→后 | 同次NCU推导MHz 前→后 |
|---:|---:|---|---|---|
| 170100 | 1.208% | 1534.788 → 1516.251 | 66.72% → 67.54% | 1739.191 → 1728.730 |
| 510300 | 0.963% | 1528.163 → 1513.442 | 67.01% → 67.66% | 1495.230 → 1561.440 |

归一化为平均SM elapsed cycles×148/W，C=40ceil(S/256)、N=ceil(S/128)、W=C×N。两shape周期只下降约1%，没有释放大块非TC预算；长shape最小时延改善更明显，但伴随同次NCU运行频率上升。不能把跨捕获时延差全部归因于去通知，也不能把两次样本的小差值视为统计显著性。

两shape实际MMA ops及tensor指令数与control分别完全相同；raw TMEM读保持27238400/81674240（1024C），写保持4524979200/40704399360（128CN）。未靠减少MMA或P写入得到收益。源语义每tile省去N−1对p0通知、N−2对p1通知；它不是实际轮询或stall次数。

## 只删除了什么

p0的arrive/wait对应同轮S0(j)→QK1(j)，仅稳态j≥1省去；p1对应S1(j)→QK0(j+1)，省去内部j=1..N−2。p1末尾通知仍由下一persistent tile消费。首KV真实score reader、首persistent例外、所有fence、MMA自身S-full、softmax Sready、stats、P/O、TMA/SMEM及首尾O交接均保留。融合的跨persistent bridge也未改动。

只修改mma与softmax_step两个函数，排除目标named barrier与编译期条件调用后，其余调用AST多重集完全一致。实际SASS中BAR.SYNC.DEFER_BLOCKING 16→15、BAR.ARV 9→8；保留的稳态p1消费者仅首轮执行，p1生产者仅末轮执行。原始首KV两处arrive和跨tile两处wait仍在。

48条MMA、24条UTCCP、12条TMA load、4条TMA store、8条P STTM.x8、所有SYNCS与FENCE以及浮点算术指令数量相同；REG128、STACK0、LOCAL0，无LDL/STL。MMA有4条寄存器分配变化、两条P store指针寄存器变化、UTCCP调度字段变化，不能声称仅改了barrier机器字。动态工作量已另行核对。

host-only CuTe布局编译算出各SFA/SFB占4列，一组共8列。实际UTCCP基址为64/68、96/100、192/196、224/228，首tile临时基址256/260、384/388，与P0 32..63和P1 160..191不相交。原QK完成保护保留，所以没有以地址冲突换取性能。

## 输出和监测证据

127/129/257/8065/8193五个H40长度×3个seed×2臂，共30个worker，每个20次重复。输出有限、重复逐位一致、与同量化输入control逐位一致。8065/8193分别覆盖N=64/65及persistent多tile，完整cubin相同；q127自动q_stage=1，处理版与control cubin相同。两个大shape也重新编译并验证完整cubin与q8193审计文件一致，再用同输入control AOT逐位检查。实际NCU报告中的完整函数机器码核验通过。

部分原eligible=false的唯一原因是pmon省略了空行表头。独立review要求其原始数据行严格为GPU 0加11个“-”，与同一次run中有表头、已解析的空行完全一致，返回码0、无stderr、无pmon PID、同次compute-app快照无foreign PID；再对整段原进程窗口和1秒padding复算。所有原telemetry/result保持不变，采用状态另列于observation_review.json。没有真实外部活动的批次被改成通过，也没有缩短这类schema审查的时间窗口。采样仍不构成绝对独占证明。

结论：score-drain通知在该constant-P流水中只暴露约1%的周期成本；结合此前内部stats-empty的无收益结果，剩余约三分之一非TC时间不能主要归给这两条通知。后续需要检查MMA自身完成等待的放置、scale/P地址生命周期和供给重叠；本轮没有删除那些等待，也不声称已经唯一定位最终瓶颈。
