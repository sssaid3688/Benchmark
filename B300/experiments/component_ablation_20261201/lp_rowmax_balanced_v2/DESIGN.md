# LP-FA4稳态row_max独立消融

母本是已验证正确的LD.RED完整FA，cubin SHA256为`1fa1d5c2e94186237a40fe87f438dc0cc5d409871be87ed132bc046ec3ef4145`。每个worker仍从同一冻结源码重新编译，并要求完整cubin逐字节匹配，随后替换已审核payload；没有在源码中删除消费者来诱发编译器DCE。

所有三臂共同冻结首个masked KV所算的row_max：0xa650和0xa660的max源寄存器改为原running max R137，保留全−inf行的safe-max选择；0xa700的running-max更新改NOP。首轮原max、sum及全部初始化保留。稳态仍计算原acc_scale、threshold、exp、row_sum、P转换与存储，以及全部MMA、搬运和握手。有效行的acc_scale为1，native/skip/execute小shape输出必须逐位相同。

| 臂 | 相对共同控制的改动 | 保留 |
|---|---|---|
| max_keep | 无 | 4次LD.RED.x32、两条局部max合并和一条running max |
| scalar_off | 0xa620/0xa630/0xa640改NOP | 原4次LD.RED及全部128个score载荷 |
| plain_load | scalar_off基础上，4次LD.RED改普通LDTM.x32 | 同样score目的寄存器、地址、宽度和后续工作 |

9个payload为三臂×O native/skip/execute。固定O两端点分别比较，O条件体只改原两个guard的predicate nibble。全部非目标机器字、PC、资源和调度字段不变，包含target槽的stall/yield/readbar/writebar/wait mask。普通load是从同函数的真实x32指令构造并重新反汇编确认，仍为实际异步读取，不能用NOP替代score载荷。

CPU数据流核验从稳态开始沿直接CFG，包含慢等待、回边、persistent重入和退出；无效的max结果在被覆盖之前不可被读取。R137由保留的首轮真实max定义，在稳态不再被写。三臂分别检查1819、2874、2874个状态，没有未知值进入地址、控制、同步或消费者。REG128、STACK0/LOCAL0，无local spill。

小shape采用H40、S8193 seed0的全部9臂，以及S8065 seed13的3个native臂，每组20次逐位重复，要求三臂同输入、同输出；不是正常FA精度声明。两个正式shape为(1,40,170100,128)与(1,40,510300,128)，各固定O策略、三臂全部测量。预热10次、正式2次，NSYS只统计主kernel设备起止时间；NCU独立捕获核对实际函数字节、MMA工作、TMEM读写、周期与频率。较大shape还与本次相同输入的max_keep AOT输出逐位比较。

这测的是共同冻结出口下max计算的执行负担。共同控制已经切断原生max→exp/重缩放的数值依赖，NOP保留了原排程；因此小收益不能证明原生max依赖延迟为零，也不是重新编译删除max后的最大收益。只有稳态max被删除，首轮masked max仍在。三个版本都改变了attention的数值过程，不能将其成绩作为正确FA优化。
