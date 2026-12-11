# LP-FA4：QK0完成等待后移实验

两个目标shape为(1,40,S,128)。两臂均为constant-P + local scale=1 + O全跳过的数学诊断，不是正确FA。完整score-drain、stats及其他同步均保留。

源代码只改变MMA角色：将稳态QK0自身的S-full等待从PV1之前移到PV1提交之后、QK1准备之前。每轮两个S-full等待及全部commit、phase、TMA释放数量不变。

## 主kernel性能与周期

预热10次、正式2次，只取NSYS主kernel设备时长最小值；初始化、量化、编译、host循环和等待均不计入。

| Shape | 原位置 ms | 后移 ms | 最小时延减少 | elapsed周期减少 | TC active 前→后 |
|---|---:|---:|---:|---:|---|
| (1,40,170100,128) | 206.290912 | 193.055537 | 6.416% | 12.349% | 66.90% → 76.33% |
| (1,40,510300,128) | 2148.305245 | 2009.788957 | 6.448% | 12.433% | 66.94% → 76.44% |

| 批次 | 两次设备时长 ms | 原eligible | 补充审查采用 |
|---|---|---|---|
| perf_control_170100_v1 | 206.290912, 216.577218 | False | True |
| perf_control_510300_v1 | 2148.305245, 2175.964381 | True | True |
| perf_defer_qk0_wait_170100_v1 | 193.055537, 202.568881 | True | True |
| perf_defer_qk0_wait_510300_v1 | 2014.536243, 2009.788957 | False | True |

| S | elapsed cycles/逻辑步 前→后 | 同次NCU推导MHz 前→后 |
|---:|---|---|
| 170100 | 1530.549 → 1341.544 | 1735.974 → 1635.916 |
| 510300 | 1529.747 → 1339.557 | 1495.854 → 1398.790 |

归一周期为平均SM elapsed cycles×148/W，W=40ceil(S/256)ceil(S/128)。两个样本不能建立微小差异的统计显著性；同次NCU频率用于解释周期与其设备时长，不可精确套到另一批NSYS最优值。

## 实际指令与工作量

完整cubin control=e3a855c31af095b9e9e23e448b8dbce6e166392ea2c9fe35e29eb22b3650a1e2；后移版=a0b1d9a4a22da1262e6eb6c06da3301e49fd8aa0d16c91ea7c6afa6cdc568c50。两个大shape均重新编译且与q8193完整cubin相同；实际NCU中的完整函数机器码再次核验。

control的QK0等待在0x45a0，PV1从0x45f0的scale copy开始；后移版PV1的四条MMA在0x4780..0x48a0，随后0x48b0保留V释放commit，0x48c0执行QK0等待，0x48e0保留p0 named等待，0x4940才开始QK1 scale copy。QK1完成等待仍在0x4ae0。这是经反汇编确认的程序顺序，不能当作异步MMA的真实执行时间线。

所有MMA、UTCCP、TMA、P STTM、LDTM、SYNCS、BAR、FENCE及浮点算术静态数量保持。REG128、STACK0、LOCAL0，无LDL/STL；MOV.SPILL和R2UR.FILL各从2增到4，编译器还有其他寄存器/调度调整，所以并非只搬一条机器指令。

动态MMA ops及tensor指令数在各shape对照完全一致。raw TMEM读仍为27238400/81674240，写为4524979200/40704399360；没有依靠减少矩阵乘或P写入得到结果。H40长度127/129/257/8065/8193、三个seed、两臂共30个worker各20次重复，全部有限且逐位稳定、同输入control逐位相同。此一致性只对诊断版本成立。

## 依赖与监测范围

QK0的S0写和scale读，与后续PV1的P1读、O1写及scale copy地址不相交；所有后续QK1可能冲突的操作前仍显式等待QK0。原P/O acquire、score-drain、SMEM consumer release、prologue和persistent边界均保留。设计依据及PTX来源见DESIGN.md；没有删除“看似重复”的两条相互保护的同步。

原eligible和telemetry保持不变，补充审查单列于observation_review.json。它只处理严格匹配本次有表头空数据行的缺表头记录，或已证明晚于GPU完成边界的缺失查询；真实外部活动不获豁免。采样仍不能证明绝对独占。所有正式批次是否采用均在表中明确列出。

本轮隔离的是等待放置与重编译后的排程收益，不是softmax数学消融，也不是证明SMEM/HBM带宽上限。解释应结合周期变化、相同实际工作量和后续局部流水采样。
