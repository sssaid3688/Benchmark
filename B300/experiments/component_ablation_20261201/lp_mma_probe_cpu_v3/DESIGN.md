# 下一步：匹配MMA角色的等待转移采样

状态：已完成四个母本的12个小shape验证和两个目标shape的32批off/on/on/off捕获。每个smoke重复20次逐位一致；所有大shape的off函数机器码与母本相同，on的六个timer位置及非目标操作数量已审查。原始44批结果均经活动窗口核验采用，细节见RESULTS.md。首轮120秒空闲等待没有满足启动条件，未启动GPU worker，随后利用空闲窗口完成了测试。完整FA的QK0等待后移没有复现constant-P诊断中的收益；本次局部采样提供了等待转移的方向性证据，不是全局隐藏比例。

## 四个独立母本

- 完整FA control：lp_native_wait_cpu_v1，cubin 1fa1d5c2e94186237a40fe87f438dc0cc5d409871be87ed132bc046ec3ef4145。
- 完整FA defer_qk0_wait：同目录，cubin 66d3b48cac011c2c6f017989c4bd41ddde199443a84dd673b0e138e8142d5da9。
- constant-P control：lp_mma_wait_cpu_v1，cubin e3a855c31af095b9e9e23e448b8dbce6e166392ea2c9fe35e29eb22b3650a1e2。
- constant-P defer_qk0_wait：同目录，cubin a0b1d9a4a22da1262e6eb6c06da3301e49fd8aa0d16c91ea7c6afa6cdc568c50。

每个母本分别有off/on探针；不得叠加score-drain或内部stats-empty删除。优先复用lp_timeline_probe_cpu_v2/base_builder_snapshot.py的参数路由方式，但只把mProbe路由到mma，不引入softmax或correction角色的采样与参数负担。

## 最小采样范围与六个边界

源码mma_warp_id=12，因此只取tid384（MMA warp lane0）、CTA0、首个m_block/head0/batch0。取8个early步骤与8个late步骤。MMA循环i对应该轮新QK的j=i+1，而同轮PV消费j−1；必须在图中明确，不能直接把i与旧softmax图的j按相同整数叠放。

每步只计算一次是否采样及buffer index，6个时间戳即时写出，避免长时间保留大量时间寄存器：

1. A：QK0 producer_commit之后、原位置等待之前。
2. B：stage1的P/O producer_acquire之前，含原位置QK0等待及循环转换。
3. C：上述P/O acquire之后。
4. D：PV1提交、V consumer_release以及可选后移QK0等待之后，QK1准备之前。
5. E：p0 named barrier之后、QK1 scale copy之前。
6. F：QK1的S-full等待之后。

A→B观察原位置等待及控制流；B→C观察P1/O1就绪等待；C→D含PV1准备/提交与后移等待；D→E观察p0通知及少量准备；E→F含QK1准备/提交及完成等待。相邻步骤F→A也可观察未包含的PV0/QK0侧程序跨度。它们都是插桩程序区间，不能把MMA提交跨度误称Tensor Core全部执行时间。

## 验证和解释条件

实现文件为build_overlay.py、run_worker.py、run_job.py、audit_binary.py。run_worker在同次输入上比较off/on，smoke重复20次检查输出与采样槽位；native额外计算原BF16输入的分块FP32参考，diagnostic仅验证与母本对应off输出一致，不冒充正确FA。run_job只在观测到空闲后启动，保留全过程活动采样；capture仅记录两次NSYS主kernel，预热10次。每个大shape重新编译并导出实际off/on机器码，不能拿8193的探针机器码替代大shape。

远端源码清单SHA256为`7fb046524ef926ce5b65b476865b4bdf7da60fe0b39a78aa1dd6a7b819b286b1`；本地清单中的母本绝对路径不同，因此清单SHA不同，逐文件源码SHA须一致。任何CPU阶段PASS均不表示GPU已通过。

probe-off与各自母本的完整.text应相同；若额外参数改变编译排程，必须明确并先建立新的匹配基线。probe-on只新增timer和probe stores及必要控制；核对MMA、LD.RED/score load、P stores、同步、动态O策略数量，特别检查REG/STACK/LDL/STL与MOV.SPILL变化。

先验证探针不改变各母本输出、所选每个槽位均写入且时间有序。两个目标大shape均要跑off/on/on/off，预热10次，只统计NSYS主kernel；每个probe buffer只属于对应最后一次launch，不擅自与两次样本的最优值绑定。若探针扰动显著或新增局部内存，则缩减窗口/边界，不把扰动后的百分比当成原kernel的全局占比。

只有观察到A→B缩短而B→C或其他区间相应增长，才能把局部等待补偿作为证据。不同CTA、不同launch、不同运行频率不能混成同一次同步观测；这些局部图仍须与普通NCU全grid周期预算分开。

## 其他仍待完成的独立分支

QK1跨迭代等待后移仍按lp_mma_wait_cpu_v1/NEXT_STEPS.md审查旧phase和末尾drain。此前2SM MMA微基准不能直接冒充LP-FA4的1CTA供给上限；SMEM/TMA/scale微基准需匹配1CTA数据布局。

完整score-exp独立消融也仍缺失。现有exp68只改无显式scoreboard的68/128条MUFU，不能扩展解释成删除所有exp。优先考虑只替换steady exp的源码版本，保留LD.RED、max/subtract、row_sum、P转换与固定O策略，并用依赖输入的volatile简单算术保持上游活性；首KV/tail mask仍保留原exp，检查有限性。不能直接把带scoreboard的MUFU改成MOV/NOP而不处理其生产者/消费者协议，也不能假定重编译自然保留其他组件。
